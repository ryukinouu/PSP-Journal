"""What is inside a Kindle file (MOBI, AZW, AZW3, PRC): its records, its
headers, its text and its index tables.  :mod:`pspjournal.kindle` makes a book
of them.

A Kindle file is a Palm database: a header of 78 bytes, a table that says
where each record begins, and the records.

* Record 0 describes the book.  It begins with sixteen bytes that say how the
  text is packed, how long it is and whether it is encrypted.  A ``MOBI``
  header follows (the character set, the format's version, where other
  records are) and after it the ``EXTH`` records: author, publisher and so on.
* The records after it are the text, about four thousand bytes of it in each,
  packed in one of three ways (:func:`palmdoc`, :class:`Huffdic`, or not at
  all), each with a few bytes at its end that are not text.
* The rest are pictures, and tables: index records (``INDX``) that list the
  book's contents and, in the newer format (KF8, what ``.azw3`` holds), the
  parts the text is put together from.

A file may hold the book twice, in the old format and then in the new one.
The first header's EXTH record 121 says at which record the second begins.

Nothing here decrypts anything: a book whose header says it is encrypted is
refused before this module is asked for its text.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass, field
from typing import Callable, Optional

__all__ = ["Damaged", "Database", "Header", "Index", "Entry", "NONE", "read_header",
           "text_of", "palmdoc", "Huffdic", "read_index", "flows_of"]

NONE = 0xFFFFFFFF                   # "there is no such record"

PACKED_NOT, PACKED_PALMDOC, PACKED_HUFFDIC = 1, 2, 17480

MAX_TEXT = 256 * 1024 * 1024        # a book's text is never this long


class Damaged(Exception):
    """The file does not hold what its own tables say it does."""


def _word(data: bytes, at: int) -> int:
    if at < 0 or at + 4 > len(data):
        raise Damaged("it is cut short")
    return struct.unpack_from(">L", data, at)[0]


def _short(data: bytes, at: int) -> int:
    if at < 0 or at + 2 > len(data):
        raise Damaged("it is cut short")
    return struct.unpack_from(">H", data, at)[0]


# ---------------------------------------------------------------------------
# the Palm database
# ---------------------------------------------------------------------------

class Database:
    """The records of a Palm database, by number."""

    def __init__(self, data: bytes) -> None:
        if len(data) < 78:
            raise Damaged("it is cut short")
        self._data = memoryview(data)
        self.kind = bytes(data[60:68])
        count = _short(data, 76)
        if count == 0 or 78 + 8 * count > len(data):
            raise Damaged("its list of records is cut short")
        starts = [struct.unpack_from(">L", data, 78 + 8 * n)[0] for n in range(count)]
        self._spans = list(zip(starts, starts[1:] + [len(data)]))
        for start, end in self._spans:
            if start > end or end > len(data):
                raise Damaged("its list of records points outside the file")

    def __len__(self) -> int:
        return len(self._spans)

    def record(self, number: int) -> bytes:
        if not 0 <= number < len(self._spans):
            raise Damaged(f"it has no record {number}")
        start, end = self._spans[number]
        return bytes(self._data[start:end])


# ---------------------------------------------------------------------------
# record 0
# ---------------------------------------------------------------------------

@dataclass
class Header:
    """What a book's first record says.  ``start`` is that record's number: 0,
    or where the second book of a file that holds two begins.  The numbers of
    other records are counted from the start of the file here, whatever the
    header counted them from."""

    start: int
    packing: int
    text_length: int
    text_records: int
    encryption: int
    version: int = 0                # 0: a plain Palm text, with no MOBI header
    codepage: int = 1252
    title: str = ""
    locale: int = 0
    huffdic: int = NONE             # the first record of the dictionary the text is packed with
    huffdic_records: int = 0
    extra: int = 0                  # which kinds of bytes follow the text in each record
    contents: int = NONE            # the index of the book's contents
    flows: int = NONE               # KF8: the table that parts the text into flows
    fragments: int = NONE           # KF8: the index of the fragments
    skeletons: int = NONE           # KF8: the index of the skeletons
    exth: dict[int, list[bytes]] = field(default_factory=dict)

    @property
    def encoding(self) -> str:
        return "utf-8" if self.codepage == 65001 else "cp1252"

    def said(self, kind: int) -> list[str]:
        """The EXTH records of one kind, as text."""
        return [value.decode(self.encoding, "replace").strip("\0 \t\r\n")
                for value in self.exth.get(kind, [])]

    def number(self, kind: int) -> Optional[int]:
        """An EXTH record that is one number."""
        for value in self.exth.get(kind, []):
            if len(value) == 4:
                return struct.unpack(">L", value)[0]
        return None


def read_header(db: Database, start: int = 0) -> Header:
    record = db.record(start)
    if len(record) < 16:
        raise Damaged("its first record is cut short")
    packing, _, text_length, text_records, _, encryption, _ = struct.unpack_from(">HHLHHHH", record)
    header = Header(start, packing, text_length, text_records, encryption)
    if record[16:20] != b"MOBI":
        return header

    length = _word(record, 20)
    end = min(16 + length, len(record))

    def word(at: int, default: int = NONE) -> int:
        return struct.unpack_from(">L", record, at)[0] if at + 4 <= end else default

    def record_number(at: int) -> int:
        """The number of another record, which a second book's header counts
        from its own first record."""
        number = word(at)
        return number if number == NONE else number + start

    header.codepage = word(0x1C, 1252)
    header.version = max(word(0x24, 1), 1)
    header.locale = word(0x5C, 0)
    header.huffdic, header.huffdic_records = record_number(0x70), word(0x74, 0)
    # (the two bytes at 0xF2 mean this only from version 5 of the format on)
    if length >= 0xE4 and header.version >= 5 and 0xF4 <= len(record):
        header.extra = struct.unpack_from(">H", record, 0xF2)[0]
    header.contents = record_number(0xF4)
    if header.version == 8:
        # (a book that is one flow may have anything where the table's number is)
        header.flows = record_number(0xC0) if word(0xC4, 0) > 1 else NONE
        header.fragments = record_number(0xF8)
        header.skeletons = record_number(0xFC)

    name_at, name_length = word(0x54, 0), word(0x58, 0)
    if 0 < name_at and name_at + name_length <= len(record):
        header.title = record[name_at:name_at + name_length].decode(header.encoding, "replace").strip("\0 ")

    at = 16 + length
    if word(0x80, 0) & 0x40 and record[at:at + 4] == b"EXTH":
        count = _word(record, at + 8)
        at += 12
        for _ in range(count):
            if at + 8 > len(record):
                break
            kind, size = struct.unpack_from(">LL", record, at)
            if size < 8 or at + size > len(record):
                break
            header.exth.setdefault(kind, []).append(record[at + 8:at + size])
            at += size
    return header


# ---------------------------------------------------------------------------
# the text
# ---------------------------------------------------------------------------

def _size_from_the_end(record: bytes, end: int) -> int:
    """A number written so that it can be read backwards from ``end``: seven
    bits to a byte, at most four bytes, the first of them marked with its top
    bit."""
    size = shift = 0
    for at in range(end - 1, max(end - 5, -1), -1):
        size |= (record[at] & 0x7F) << shift
        shift += 7
        if record[at] & 0x80:
            break
    return size


def _text_part(record: bytes, extra: int) -> bytes:
    """A text record without what follows the text in it.

    Each bit of ``extra`` from the second up stands for an entry at the end of
    the record that ends with its own size; the highest bit's entry is the
    last.  The lowest bit stands for the rest of a character that began in
    the last bytes of the text: the last byte's two low bits say how many
    bytes that is.  (The next record begins with those bytes too.)
    """
    end = len(record)
    for bit in range(15, 0, -1):
        if extra >> bit & 1:
            end -= min(_size_from_the_end(record, end), end)
    if extra & 1 and end > 0:
        end -= min((record[end - 1] & 3) + 1, end)
    return record[:end]


_PLAIN_RUN = re.compile(rb"[\x00\x09-\x7f]+")


def palmdoc(data: bytes) -> bytes:
    """Unpack text packed the PalmDOC way.

    A byte from 1 to 8 says that so many bytes follow as they are.  A byte
    from 0x80 to 0xBF and the byte after it are a pair: of their low fourteen
    bits, eleven say how far back in the text already unpacked to go, and
    three how many bytes (plus three) to repeat from there.  A byte from 0xC0
    up is a space and a letter.  Every other byte is itself.
    """
    out = bytearray()
    at, end = 0, len(data)
    while at < end:
        run = _PLAIN_RUN.match(data, at)
        if run is not None:
            out += run.group()
            at = run.end()
            continue
        byte = data[at]
        at += 1
        if byte <= 8:
            out += data[at:at + byte]
            at += byte
        elif byte >= 0xC0:
            out.append(0x20)
            out.append(byte ^ 0x80)
        elif at < end:
            pair = (byte << 8 | data[at]) & 0x3FFF
            at += 1
            back, count = pair >> 3, (pair & 7) + 3
            if not 0 < back <= len(out):
                continue                # (it points before the text's beginning: nothing to repeat)
            begin = len(out) - back
            if back >= count:
                out += out[begin:begin + count]
            else:                       # it repeats bytes it is still writing
                for n in range(count):
                    out.append(out[begin + n])
    return bytes(out)


class Huffdic:
    """Text packed with a dictionary of phrases and a Huffman code (what
    Mobipocket Creator called "high compression").

    The ``HUFF`` record holds two tables for reading the code.  The first has
    an entry for each value of a code's first eight bits: a code's length when
    it is no longer than that, with the number that code minus which gives the
    phrase; or else the length to begin looking from.  The second gives, for
    each length from 1 to 32 bits, the lowest code of that length and the
    number that a code of that length is taken from.  Codes are compared as
    32-bit numbers, their own bits at the top.

    The ``CDIC`` records hold the phrases.  A phrase marked as ready is text;
    one that is not is itself packed with this code.
    """

    def __init__(self, huff: bytes, cdics: list[bytes]) -> None:
        if huff[:4] != b"HUFF" or len(huff) < 24:
            raise Damaged("the table its text is packed with is missing")
        first_at, second_at = _word(huff, 8), _word(huff, 12)
        if first_at + 1024 > len(huff) or second_at + 256 > len(huff):
            raise Damaged("the table its text is packed with is cut short")
        self._quick = [(value & 0x1F, bool(value & 0x80), value >> 8)
                       for value in struct.unpack_from(">256L", huff, first_at)]
        pairs = struct.unpack_from(">64L", huff, second_at)
        self._lowest = [0] * 33
        self._top = [0] * 33
        for length in range(1, 33):
            self._lowest[length] = pairs[2 * length - 2] << (32 - length)
            self._top[length] = ((pairs[2 * length - 1] + 1) << (32 - length)) - 1

        self._phrases: list[Optional[tuple[bytes, bool]]] = []
        for cdic in cdics:
            if cdic[:4] != b"CDIC" or len(cdic) < 16:
                raise Damaged("the dictionary its text is packed with is missing")
            head, total, bits = struct.unpack_from(">LLL", cdic, 4)
            count = min(1 << bits, total - len(self._phrases))
            if count < 0 or head + 2 * count > len(cdic):
                raise Damaged("the dictionary its text is packed with is cut short")
            for (offset,) in struct.iter_unpack(">H", cdic[head:head + 2 * count]):
                size = _short(cdic, head + offset)
                begin = head + offset + 2
                self._phrases.append((cdic[begin:begin + (size & 0x7FFF)], bool(size & 0x8000)))

    def _phrase(self, number: int) -> bytes:
        if not 0 <= number < len(self._phrases):
            raise Damaged("its text uses a phrase its dictionary does not have")
        entry = self._phrases[number]
        if entry is None:
            raise Damaged("a phrase of its dictionary is made of itself")
        phrase, ready = entry
        if not ready:
            self._phrases[number] = None        # (while it is being unpacked)
            phrase = self.unpack(phrase)
            self._phrases[number] = (phrase, True)
        return phrase

    def unpack(self, data: bytes) -> bytes:
        out = bytearray()
        size = len(data)
        bits = have = at = 0            # the bits read and not yet used, and how many they are
        left = 8 * size
        while True:
            while have < 32:
                bits = bits << 8 | (data[at] if at < size else 0)
                at += 1
                have += 8
            code = bits >> (have - 32) & 0xFFFFFFFF
            length, whole, top = self._quick[code >> 24]
            if length == 0:
                raise Damaged("its text is packed with a code that is not in its table")
            if whole:
                top = ((top + 1) << (32 - length)) - 1
            else:
                while code < self._lowest[length]:
                    length += 1
                    if length > 32:
                        raise Damaged("its text is packed with a code that is not in its table")
                top = self._top[length]
            left -= length
            if left < 0:
                break
            have -= length
            bits &= (1 << have) - 1
            out += self._phrase((top - code) >> (32 - length))
        return bytes(out)


def text_of(db: Database, header: Header) -> bytes:
    """All of the book's text, unpacked, as the bytes it is stored in."""
    if header.text_length > MAX_TEXT:
        raise Damaged("it says its text is longer than any book's")
    unpack: Callable[[bytes], bytes]
    if header.packing == PACKED_NOT:
        unpack = bytes
    elif header.packing == PACKED_PALMDOC:
        unpack = palmdoc
    elif header.packing == PACKED_HUFFDIC:
        if header.huffdic == NONE or header.huffdic_records < 1:
            raise Damaged("the table its text is packed with is missing")
        unpack = Huffdic(db.record(header.huffdic),
                         [db.record(header.huffdic + n)
                          for n in range(1, header.huffdic_records)]).unpack
    else:
        raise Damaged(f"its text is packed in a way that is not known (number {header.packing})")
    first = header.start + 1
    return b"".join(unpack(_text_part(db.record(number), header.extra))
                    for number in range(first, first + header.text_records))


def flows_of(db: Database, header: Header, text: bytes) -> list[bytes]:
    """The flows a KF8 book's text is parted into: the pages first, then its
    style sheets.  The ``FDST`` record lists where each begins and ends."""
    if header.flows == NONE:
        return [text]
    table = db.record(header.flows)
    if table[:4] != b"FDST":
        return [text]
    at, count = _word(table, 4), _word(table, 8)
    if at + 8 * count > len(table):
        raise Damaged("its table of flows is cut short")
    spans = [struct.unpack_from(">LL", table, at + 8 * n) for n in range(count)]
    return [text[begin:end] for begin, end in spans] or [text]


# ---------------------------------------------------------------------------
# index tables
# ---------------------------------------------------------------------------

@dataclass
class Entry:
    key: bytes
    tags: dict[int, list[int]]

    def first(self, tag: int, default: Optional[int] = None) -> Optional[int]:
        values = self.tags.get(tag)
        return values[0] if values else default


@dataclass
class Index:
    entries: list[Entry]
    strings: list[bytes]            # the records that hold the entries' texts
    encoding: str = "utf-8"

    def text(self, offset: Optional[int]) -> str:
        """The text at ``offset``: its high part is the record, its low
        sixteen bits the place in it, where the text's length comes first."""
        if offset is None:
            return ""
        record, at = offset >> 16, offset & 0xFFFF
        if record >= len(self.strings) or at >= len(self.strings[record]):
            return ""
        data = self.strings[record]
        size, at = _number(data, at)
        return data[at:at + size].decode(self.encoding, "replace")


def _number(data: bytes, at: int) -> tuple[int, int]:
    """A number of seven bits to a byte, the last byte marked with its top
    bit.  Returns it and where the next thing begins."""
    value = 0
    while True:
        if at >= len(data):
            raise Damaged("an entry of an index is cut short")
        byte = data[at]
        at += 1
        value = value << 7 | (byte & 0x7F)
        if byte & 0x80:
            return value, at


def _tag_table(record: bytes, at: int) -> tuple[int, list[tuple[int, int, int, int]]]:
    """The ``TAGX`` part of an index's first record: how many control bytes
    each entry begins with, and for each tag its number, how many values make
    one of it, which bits of a control byte count it, and whether the next
    control byte begins after it."""
    if record[at:at + 4] != b"TAGX":
        raise Damaged("an index does not say what its entries hold")
    size, control_bytes = _word(record, at + 4), _word(record, at + 8)
    if size < 12 or at + size > len(record):
        raise Damaged("an index's list of tags is cut short")
    return control_bytes, [struct.unpack_from(">BBBB", record, where)        # type: ignore[misc]
                           for where in range(at + 12, at + size - 3, 4)]


def _entry(data: bytes, control_bytes: int, table: list[tuple[int, int, int, int]]) -> Entry:
    if not data:
        raise Damaged("an entry of an index is empty")
    at = 1 + data[0]
    key = data[1:at]
    control = data[at:at + control_bytes]
    at += control_bytes

    # What each tag has: so many values, or - when all the bits of a mask of
    # several bits are set - so many bytes of values, a number that follows
    # the control bytes.
    plan: list[tuple[int, int, Optional[int], int]] = []
    which = 0
    for tag, per_value, mask, last in table:
        if last & 1:
            which += 1
            continue
        if which >= len(control) or not mask:
            continue
        bits = control[which] & mask
        if not bits:
            continue
        if bits == mask and mask & (mask - 1):
            size, at = _number(data, at)
            plan.append((tag, per_value, None, size))
        else:
            plan.append((tag, per_value, bits >> ((mask & -mask).bit_length() - 1), 0))

    tags: dict[int, list[int]] = {}
    for tag, per_value, count, size in plan:
        values = []
        if count is not None:
            for _ in range(count * per_value):
                value, at = _number(data, at)
                values.append(value)
        else:
            end = at + size
            while at < end:
                value, at = _number(data, at)
                values.append(value)
        tags[tag] = values
    return Entry(key, tags)


def read_index(db: Database, first: int) -> Index:
    """Read an index: the record ``first``, which describes it, the records
    of entries after it, and the records of texts after those."""
    head = db.record(first)
    if head[:4] != b"INDX":
        raise Damaged("an index is not where the book says it is")
    records, codepage, texts = _word(head, 24), _word(head, 28), _word(head, 52)
    control_bytes, table = _tag_table(head, _word(head, 4))
    if records > len(db) or texts > len(db):
        raise Damaged("an index says it is longer than the file")

    entries: list[Entry] = []
    for number in range(first + 1, first + 1 + records):
        record = db.record(number)
        if record[:4] != b"INDX":
            raise Damaged("an index is cut short")
        places_at, count = _word(record, 20), _word(record, 24)
        if record[places_at:places_at + 4] != b"IDXT" or places_at + 4 + 2 * count > len(record):
            raise Damaged("an index's list of entries is cut short")
        places = [struct.unpack_from(">H", record, places_at + 4 + 2 * n)[0] for n in range(count)]
        for begin, end in zip(places, places[1:] + [places_at]):
            if not begin < end <= len(record):
                raise Damaged("an index's list of entries points outside it")
            entries.append(_entry(record[begin:end], control_bytes, table))
    strings = [db.record(number) for number in range(first + 1 + records, first + 1 + records + texts)]
    return Index(entries, strings, "utf-8" if codepage == 65001 else "cp1252")
