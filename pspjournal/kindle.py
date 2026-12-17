"""Kindle books (MOBI, AZW, AZW3, PRC) as a :class:`pspjournal.ao3.Work`.

:mod:`pspjournal.kindlefile` reads the file: its records, its text and its
tables.  Here the book is put together from them as the EPUB it nearly is,
which is then read the way an EPUB is (:mod:`pspjournal.epub`).

* A book in the newer format (KF8, what ``.azw3`` holds) is pages and style
  sheets.  A page is a skeleton with pieces of text put into it, at the
  places a table names.  A link names its target by the piece it is in and
  how far into that piece.
* A book in the older format is one long page, in which a link names its
  target by how many bytes into the page it is.

Either may have a table of contents: an index of names and places.  Each
place a link or the contents point to is given a name in its page, and the
contents become the EPUB's.

A book with copy protection - what a Kindle shop sells - is recognised before
anything is unpacked, and refused.  Nothing here removes protection.
"""

from __future__ import annotations

import bisect
import html
import re
import struct
import tempfile
import zipfile
from pathlib import Path
from typing import Optional
from urllib.parse import quote

from .ao3 import Work
from .ebook import BookError, ProtectedBookError
from .kindlefile import (NONE, Damaged, Database, Entry, Header, flows_of, read_header, read_index,
                         text_of)

__all__ = ["read_kindle", "protection", "book_files"]

# what a book says about itself (EXTH records), by their numbers
_AUTHOR, _PUBLISHER, _DESCRIPTION, _PUBLISHED = 100, 101, 103, 106
_NEWER_BOOK = 121               # the record at which the same book begins again, in the newer format
_TITLE, _LANGUAGE = 503, 524

# an entry of the contents: where it points, its name, its level, the entries under it
_AT, _NAME, _LEVEL, _PIECE, _FIRST_UNDER, _LAST_UNDER = 1, 3, 4, 6, 22, 23
# a skeleton: how many pieces go into it; a skeleton or a piece: where it is and how long
_PIECES, _SPAN = 1, 6

# The language of a book that only gives the number Windows has for it.
_LANGUAGES = {1: "ar", 2: "bg", 3: "ca", 4: "zh", 5: "cs", 6: "da", 7: "de", 8: "el", 9: "en",
              10: "es", 11: "fi", 12: "fr", 13: "he", 14: "hu", 15: "is", 16: "it", 17: "ja",
              18: "ko", 19: "nl", 20: "no", 21: "pl", 22: "pt", 24: "ro", 25: "ru", 26: "hr",
              27: "sk", 29: "sv", 30: "th", 31: "tr", 33: "id", 34: "uk", 36: "sl", 37: "et",
              38: "lv", 39: "lt", 42: "vi"}

_CONTAINER = ('<?xml version="1.0"?>\n'
              '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
              '<rootfiles><rootfile full-path="content.opf" '
              'media-type="application/oebps-package+xml"/></rootfiles></container>')

_BODY = re.compile(rb"<body\b", re.I)
_ID = re.compile(rb"""\sid\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.I)
_PIECE_LINK = re.compile(rb"kindle:pos:fid:([0-9A-Va-v]{4}):off:([0-9A-Va-v]{10})")
_BYTE_LINK = re.compile(rb"""(<[^<>]*?\s)filepos\s*=\s*["']?(\d+)["']?""", re.I)
_NOT_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")


def _protected(name: str) -> ProtectedBookError:
    return ProtectedBookError(
        f"{name} is copy-protected (DRM), as the books a Kindle shop sells are. "
        "PSP-Journal cannot open protected books.")


def protection(path: Path) -> int:
    """How the book's text is locked: 0 when it is not.

    A Kindle book is a Palm database.  Its first record begins with sixteen
    bytes that say how the text is packed and, in the last word but one,
    whether it is encrypted.
    """
    damaged = BookError(f"{Path(path).name} is damaged, or not a Kindle book.")
    try:
        with open(path, "rb") as fh:
            head = fh.read(86)
            if len(head) < 86 or struct.unpack(">H", head[76:78])[0] == 0:
                raise damaged
            fh.seek(struct.unpack(">L", head[78:82])[0])
            first = fh.read(16)
    except OSError as exc:
        raise BookError(f"Could not read {Path(path).name}: {exc}") from exc
    if len(first) < 16:
        raise damaged
    return struct.unpack(">H", first[12:14])[0]


def read_kindle(path: Path) -> Work:
    """Read a Kindle book.  Raises :class:`pspjournal.ebook.BookError` when it
    is protected, damaged, or one of whole pages and not of text."""
    from .epub import read_epub

    path = Path(path)
    if protection(path):
        raise _protected(path.name)
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise BookError(f"Could not read {path.name}: {exc}") from exc
    try:
        files = _unpack(data)
    except (Damaged, ArithmeticError, LookupError, ValueError, struct.error, RecursionError) as exc:
        raise BookError(f"{path.name} is damaged, or not a Kindle book that can be read "
                        f"({str(exc) or type(exc).__name__}).") from exc
    if files is None:
        raise BookError(f"{path.name} is a Kindle book of whole pages (Print Replica), "
                        "not of text: there is nothing in it to read as a story.")
    with tempfile.TemporaryDirectory(prefix="pspjournal-") as tmp:
        epub = Path(tmp) / "book.epub"
        with zipfile.ZipFile(epub, "w", zipfile.ZIP_STORED) as archive:
            for name, content in files.items():
                archive.writestr(name, content)
        work = read_epub(epub, name=path.name)
    work.source = "kindle"
    return work


def _unpack(data: bytes) -> Optional[dict[str, bytes]]:
    """The files of the EPUB that the book is.  None for a book of whole pages."""
    db = Database(data)
    first = header = read_header(db)
    if header.encryption:
        raise Damaged("it is encrypted")
    # a file may hold the book twice: the newer format is the one to read
    again = first.number(_NEWER_BOOK)
    if first.version != 8 and again is not None and 0 < again < len(db):
        try:
            newer = read_header(db, again)
        except Damaged:
            newer = None
        if newer is not None and newer.version == 8 and not newer.encryption:
            header = newer

    def said(kind: int) -> list[str]:
        return header.said(kind) or first.said(kind)

    about = {
        "title": (said(_TITLE) or [header.title or first.title])[0],
        "authors": said(_AUTHOR),
        "publisher": (said(_PUBLISHER) or [""])[0],
        "description": (said(_DESCRIPTION) or [""])[0],
        "published": (said(_PUBLISHED) or [""])[0],
        "language": (said(_LANGUAGE) or [_LANGUAGES.get(first.locale & 0xFF, "")])[0],
    }
    text = text_of(db, header)
    if text.startswith(b"%MOP"):
        return None
    contents = _contents(db, header)
    if header.version == 8:
        pages, styles, listed = _newer_pages(db, header, text, contents)
    else:
        pages, styles, listed = _older_page(header, text, contents)
    return book_files(about, pages, styles, listed)


# ---------------------------------------------------------------------------
# the table of contents
# ---------------------------------------------------------------------------

def _contents(db: Database, header: Header) -> list[tuple[str, Entry]]:
    """The names of the contents and their entries, in the order a table of
    contents lists them: each one followed by the ones under it.  (The index
    has them level by level.)"""
    if header.contents == NONE or header.contents >= len(db):
        return []
    try:
        index = read_index(db, header.contents)
    except Damaged:
        return []                       # a book whose contents cannot be read is still a book
    entries = index.entries
    order: list[int] = []
    seen: set[int] = set()

    def add(number: int) -> None:
        if number in seen:
            return
        seen.add(number)
        order.append(number)
        first, last = entries[number].first(_FIRST_UNDER), entries[number].first(_LAST_UNDER)
        if first is not None and last is not None:
            for under in range(first, min(last, len(entries) - 1) + 1):
                add(under)

    for number, entry in enumerate(entries):
        if not entry.first(_LEVEL, 0):
            add(number)
    for number in range(len(entries)):  # (and any whose place in the table is not said)
        add(number)
    listed = []
    for number in order:
        name = " ".join(index.text(entries[number].first(_NAME)).split())
        if name:
            listed.append((name, entries[number]))
    return listed


# ---------------------------------------------------------------------------
# the newer format
# ---------------------------------------------------------------------------

def _whole(key: bytes) -> int:
    try:
        return int(key)
    except ValueError:
        raise Damaged("a piece of its text does not say where it goes") from None


def _span(entry: Entry) -> tuple[int, int]:
    values = entry.tags.get(_SPAN, [])
    if len(values) < 2:
        raise Damaged("a piece of its text does not say how long it is")
    return values[0], values[1]


def _after_tag(page: bytearray, spot: int) -> int:
    """``spot``, or where the tag that it is inside of ends."""
    if page.rfind(b"<", 0, spot) > page.rfind(b">", 0, spot):
        end = page.find(b">", spot)
        return end + 1 if end >= 0 else spot
    return spot


def _name_place(page: bytearray, at: int, name: bytes) -> bytes:
    """Give the place ``at`` in a page a name that a link can point to, and
    return the name.

    The tag that begins there, or that the place is inside of, or else the
    last one that opens before it, gets the id ``name`` - unless it has an id,
    which is then the name.  Empty when the place is before the page's text
    begins: a link to it is a link to the page.
    """
    body = _BODY.search(page)
    floor = body.start() if body else 0
    begin = page.rfind(b"<", 0, at + 1)
    while begin > floor:
        end = page.find(b">", begin)
        if end < 0:
            break
        if page[begin + 1:begin + 2] not in (b"/", b"!", b"?"):
            has = _ID.search(bytes(page[begin:end + 1]))
            if has is not None:
                return has.group(1) or has.group(2) or b""
            spot = end - 1 if page[end - 1:end] == b"/" else end
            page[spot:spot] = b' id="' + name + b'"'
            return name
        begin = page.rfind(b"<", 0, begin)
    return b""


def _newer_pages(db: Database, header: Header, text: bytes, contents: list[tuple[str, Entry]]):
    flows = flows_of(db, header, text)
    markup = flows[0]
    pieces = read_index(db, header.fragments).entries if header.fragments != NONE else []
    skeletons = read_index(db, header.skeletons).entries if header.skeletons != NONE else []

    # Each page: its skeleton, with its pieces put in.  The pieces follow the
    # skeleton in the text, in order; a piece's key is the place it goes to,
    # counted from the beginning of the text as it is once put together.
    spots = [_whole(piece.key) for piece in pieces]
    begins: list[int] = []
    pages: list[bytearray] = []
    used = 0
    for skeleton in skeletons:
        begin, size = _span(skeleton)
        page = bytearray(markup[begin:begin + size])
        at = begin + size
        for number in range(used, min(used + (skeleton.first(_PIECES) or 0), len(pieces))):
            _, length = _span(pieces[number])
            spot = _after_tag(page, min(max(spots[number] - begin, 0), len(page)))
            spots[number] = begin + spot
            page[spot:spot] = markup[at:at + length]
            at += length
        used += skeleton.first(_PIECES) or 0
        begins.append(begin)
        pages.append(page)
    if not pages:                       # no table of skeletons: the text is one page
        begins, pages = [0], [bytearray(markup)]

    def place_of(piece: int, off: int) -> Optional[int]:
        return spots[piece] + off if 0 <= piece < len(spots) else None

    # the places the contents and the links point to, page by page
    wanted: list[set[int]] = [set() for _ in pages]

    def want(place: Optional[int]) -> None:
        if place is not None and place >= begins[0]:
            wanted[bisect.bisect_right(begins, place) - 1].add(place)

    points: list[Optional[int]] = []
    for _, entry in contents:
        pair = entry.tags.get(_PIECE, [])
        place = place_of(pair[0], pair[1]) if len(pair) >= 2 else entry.first(_AT)
        points.append(place)
        want(place)
    for page in pages:
        for link in _PIECE_LINK.finditer(page):
            want(place_of(int(link.group(1), 32), int(link.group(2), 32)))

    names: dict[int, tuple[str, bytes]] = {}        # place -> (file, name)
    files = ["page%04d.xhtml" % number for number in range(len(pages))]
    for number, page in enumerate(pages):
        for place in sorted(wanted[number], reverse=True):
            at = min(place - begins[number], len(page))
            names[place] = (files[number], _name_place(page, at, b"kindle-%d" % place))

    def address(place: Optional[int]) -> str:
        if place not in names:
            return files[0]
        file, name = names[place]
        return file + ("#" + quote(name.decode("utf-8", "replace"), safe="") if name else "")

    def link_to(link: "re.Match[bytes]") -> bytes:
        place = place_of(int(link.group(1), 32), int(link.group(2), 32))
        return address(place).encode("utf-8") if place in names else link.group()

    out = {file: _PIECE_LINK.sub(link_to, bytes(page)) for file, page in zip(files, pages)}
    styles = [flow for flow in flows[1:] if b"<svg" not in flow[:2048].lower()]
    listed = [(name, address(place)) for (name, _), place in zip(contents, points)]
    return out, styles, listed


# ---------------------------------------------------------------------------
# the older format
# ---------------------------------------------------------------------------

def _older_page(header: Header, text: bytes, contents: list[tuple[str, Entry]]):
    file = "book.html"
    points = [entry.first(_AT) for _, entry in contents]
    wanted = {int(link.group(2)) for link in _BYTE_LINK.finditer(text)}
    wanted.update(place for place in points if place is not None)
    body = _BODY.search(text)
    floor = body.end() if body else 0
    page = bytearray(text)
    named: set[int] = set()
    for place in sorted(wanted, reverse=True):
        if floor < place <= len(page):
            spot = place
            if page.rfind(b"<", 0, spot) > page.rfind(b">", 0, spot):
                spot = page.rfind(b"<", 0, spot)        # (inside a tag: before it, then)
            if spot > floor:
                page[spot:spot] = b'<a id="filepos%d"></a>' % place
                named.add(place)

    def link_to(link: "re.Match[bytes]") -> bytes:
        return link.group(1) + b'href="#filepos%d"' % int(link.group(2))

    # as UTF-8, and marked as such: the page may say that it is something else
    words = _BYTE_LINK.sub(link_to, bytes(page)).decode(header.encoding, "replace")
    listed = [(name, file + ("#filepos%d" % place if place in named else ""))
              for (name, _), place in zip(contents, points)]
    return {file: b"\xef\xbb\xbf" + words.encode("utf-8")}, [], listed


# ---------------------------------------------------------------------------
# the EPUB
# ---------------------------------------------------------------------------

def _xml(text: str) -> str:
    return html.escape(_NOT_XML.sub("", text), quote=True)


def book_files(about: dict, pages: dict[str, bytes], styles: list[bytes],
               contents: list[tuple[str, str]]) -> dict[str, bytes]:
    """The files of an EPUB: ``pages`` in reading order, by name; style
    sheets; and a table of contents of names and the addresses they point to
    (a page, or ``page#name``).  ``about`` has the title, the authors, and
    what else is known: publisher, description, published, language."""
    package = ['<?xml version="1.0" encoding="utf-8"?>',
               '<package version="2.0" xmlns="http://www.idpf.org/2007/opf" unique-identifier="id">',
               '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">',
               f'<dc:title>{_xml(about.get("title") or "")}</dc:title>']
    package += [f"<dc:creator>{_xml(author)}</dc:creator>" for author in about.get("authors") or []]
    for key, element in (("language", "language"), ("publisher", "publisher"),
                         ("description", "description"), ("published", "date")):
        if about.get(key):
            package.append(f"<dc:{element}>{_xml(about[key])}</dc:{element}>")
    package += ["</metadata>", "<manifest>",
                '<item id="ncx" media-type="application/x-dtbncx+xml" href="toc.ncx"/>']
    files: dict[str, bytes] = {"mimetype": b"application/epub+zip",
                               "META-INF/container.xml": _CONTAINER.encode("utf-8")}
    for number, name in enumerate(pages):
        kind = "application/xhtml+xml" if name.endswith(".xhtml") else "text/html"
        package.append(f'<item id="page{number}" media-type="{kind}" href="{_xml(name)}"/>')
    for number, style in enumerate(styles):
        package.append(f'<item id="style{number}" media-type="text/css" href="style{number:04d}.css"/>')
        files[f"style{number:04d}.css"] = style
    package += ["</manifest>", '<spine toc="ncx">']
    package += [f'<itemref idref="page{number}"/>' for number in range(len(pages))]
    package += ["</spine>", "</package>"]

    ncx = ['<?xml version="1.0" encoding="utf-8"?>',
           '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">', "<navMap>"]
    for number, (name, address) in enumerate(contents, 1):
        ncx.append(f'<navPoint id="n{number}" playOrder="{number}"><navLabel><text>{_xml(name)}</text>'
                   f'</navLabel><content src="{_xml(address)}"/></navPoint>')
    ncx += ["</navMap>", "</ncx>"]

    files["content.opf"] = "\n".join(package).encode("utf-8")
    files["toc.ncx"] = "\n".join(ncx).encode("utf-8")
    files.update(pages)
    return files
