"""Books from files on the computer: EPUB, FictionBook, plain text, Markdown, web pages.

    file  ->  kind_of()  ->  read_book()  ->  Work  ->  bundle.write_bundle()  ->  story folder

A book becomes the same :class:`pspjournal.ao3.Work` that a story from AO3
does, so everything after this module - the converter, the story folder, the
reader on the PSP - is the one stories use.  ``Work.source`` says it is a book.

What kind of file something is, is told from what is in it, not from its name.

Books with copy protection (DRM) are recognised and refused.  Nothing here
removes protection.
"""

from __future__ import annotations

import logging
import re
import unicodedata
import warnings
import zipfile
import zlib
from collections import Counter
from pathlib import Path
from typing import Optional

from bs4 import BeautifulSoup
from bs4.element import NavigableString, Tag

from .ao3 import AO3Error, Chapter, Work
from .textnorm import Normalizer

# What reading a zip that is damaged, cut short, locked with a password or
# packed in a way Python cannot unpack may raise.
ZIP_ERRORS = (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, OSError, NotImplementedError,
              ValueError)

# (a page with a few bytes that are no text is read all the same, and quietly)
logging.getLogger("bs4.dammit").setLevel(logging.ERROR)

__all__ = ["BookError", "ProtectedBookError", "UnreadableScriptError", "BOOK_KINDS",
           "kind_of", "read_book"]

# The kinds of file read_book() makes a book of.
BOOK_KINDS = ("epub", "kindle", "fb2", "docx", "html", "text", "markdown")

READS = ("PSP-Journal reads EPUB, Kindle (MOBI, AZW3), FictionBook (FB2), Word (.docx), plain "
         "text, Markdown and HTML files.")

MAX_TEXT_FILE = 64 * 1024 * 1024    # a text, HTML or FB2 file larger than this is not a book
TINY = 30                           # words: less is a title page, a part heading, a dedication

_WORDS = re.compile(r"[^\W_]+(?:['’-][^\W_]+)*")
_HEADINGS = ("h1", "h2", "h3", "h4", "h5", "h6")
_WRAPPERS = ("div", "section", "article", "main", "body")
_DROPPED = ("script", "style", "noscript", "template", "nav", "svg", "head")
_PAGE_CLASSES = frozenset(("pagenum", "pageno", "pagebreak", "page-number", "page-break"))
_NOTE_TYPES = frozenset(("footnote", "endnote", "rearnote", "note"))

_LANGUAGES = {
    "en": "English", "fr": "French", "de": "German", "es": "Spanish", "it": "Italian",
    "pt": "Portuguese", "nl": "Dutch", "sv": "Swedish", "da": "Danish", "no": "Norwegian",
    "nb": "Norwegian", "fi": "Finnish", "pl": "Polish", "cs": "Czech", "sk": "Slovak",
    "hu": "Hungarian", "ro": "Romanian", "bg": "Bulgarian", "ru": "Russian", "uk": "Ukrainian",
    "sr": "Serbian", "hr": "Croatian", "sl": "Slovenian", "el": "Greek", "tr": "Turkish",
    "la": "Latin", "ca": "Catalan", "vi": "Vietnamese", "id": "Indonesian", "eo": "Esperanto",
    "ja": "Japanese", "zh": "Chinese", "ko": "Korean", "ar": "Arabic", "he": "Hebrew",
}


class BookError(AO3Error):
    """A file could not be made into a book.  The message is fit to show."""


class ProtectedBookError(BookError):
    """The book has copy protection (DRM), which is never removed here."""


class UnreadableScriptError(BookError):
    """The book is written in a script the PSP reader has no font for."""


# ---------------------------------------------------------------------------
# small tools the format modules share
# ---------------------------------------------------------------------------

def make_soup(markup: "str | bytes") -> BeautifulSoup:
    """Parse a page with the parser that forgives the most.  (A book's pages
    are XHTML, and it would rather be told so: it need not be.)"""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return BeautifulSoup(markup, "html.parser")


def new_holder() -> Tag:
    """An empty <div> to gather a chapter's content in."""
    return BeautifulSoup("", "html.parser").new_tag("div")


def one_line(text: Optional[str]) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def word_count(el: Optional[Tag]) -> int:
    return len(_WORDS.findall(el.get_text(" "))) if el is not None else 0


def language_name(code: str) -> str:
    """"en-GB" -> "English"; a code that is not in the list stays as it is."""
    code = one_line(code)
    return _LANGUAGES.get(code.replace("_", "-").split("-")[0].lower(), code)


def nice_name(stem: str) -> str:
    """A title from a file's name, for a file that does not say its own."""
    return one_line(stem.replace("_", " ")) or "Untitled"


def collect_css(soup: Tag) -> str:
    return "\n".join(style.get_text() for style in soup.find_all("style"))


def decode_text(data: bytes) -> str:
    """A text file's bytes as text, whatever encoding it was saved in."""
    for mark, encoding in ((b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe", "utf-16"),
                           (b"\xfe\xff", "utf-16")):
        if data.startswith(mark):
            return data.decode(encoding, "replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        pass
    return data.decode(_guess_encoding(data), "replace")


# Languages whose old Windows encoding is cp1250, not cp1252.
_CENTRAL_EUROPEAN = frozenset(("Polish", "Czech", "Slovak", "Hungarian", "Croatian", "Slovene",
                               "Romanian"))


def _guess_encoding(data: bytes) -> str:
    """The encoding of text that is not UTF-8.

    The detector cannot tell the two Windows encodings of the Latin alphabet
    apart by the bytes alone - most text is valid in both - so between those
    two the language it found decides, and the western one wins a draw.
    """
    try:
        from charset_normalizer import from_bytes
        matches = list(from_bytes(data[:256 * 1024]))
    except Exception:                                                 # noqa: BLE001
        matches = []                    # (not installed, or it gave up)
    if not matches:
        return "cp1252"
    best = matches[0]
    latin = {m.encoding: m for m in matches if m.encoding in ("cp1250", "cp1252")}
    if best.encoding in latin:
        if "cp1250" in latin and latin["cp1250"].language in _CENTRAL_EUROPEAN:
            return "cp1250"
        if "cp1252" in latin and latin["cp1252"].chaos <= best.chaos:
            return "cp1252"
    return best.encoding


def tidy(root: Tag) -> None:
    """Take out what is not the book: scripts, a page's menus, pictures with
    no description, the page numbers of a printed edition."""
    for el in root.find_all(True):
        if el.decomposed:
            continue
        name = el.name
        if name in _DROPPED:
            el.decompose()
        elif name == "img" and not (el.get("alt") or el.get("title") or "").strip():
            el.decompose()
        else:
            classes = el.get("class") or ()
            if isinstance(classes, str):
                classes = classes.split()
            if ("pagebreak" in (el.get("epub:type") or "") or el.get("role") == "doc-pagebreak"
                    or any(c.lower() in _PAGE_CLASSES for c in classes)):
                el.decompose()


def _meaningful(node: Tag) -> list:
    return [c for c in node.children if isinstance(c, Tag) or str(c).strip()]


def flow_of(body: Tag) -> Tag:
    """The element whose children are the book's paragraphs: ``body``, or the
    wrapper inside it that holds everything."""
    node = body
    while True:
        kids = _meaningful(node)
        if len(kids) == 1 and isinstance(kids[0], Tag) and kids[0].name in _WRAPPERS:
            node = kids[0]
        else:
            return node


def top_of(el: Tag, container: Tag) -> Optional[Tag]:
    """The child of ``container`` that ``el`` is, or is somewhere inside of."""
    node: Optional[Tag] = el
    while node is not None and node.parent is not container:
        node = node.parent
    return node


def cut(container: Tag, starts: list[tuple[Tag, str]]) -> tuple[Tag, list[tuple[str, Tag]]]:
    """Cut the children of ``container`` into pieces, each beginning at one of
    ``starts`` (a child of the container and the piece's name).  Returns what
    came before the first piece, and the pieces."""
    names: dict[int, str] = {}
    for top, name in starts:
        names.setdefault(id(top), name)
    lead = new_holder()
    pieces: list[tuple[str, Tag]] = []
    current = lead
    for child in list(container.children):
        if id(child) in names:
            current = new_holder()
            pieces.append((names[id(child)], current))
        current.append(child.extract())
    return lead, pieces


def split_at_headings(body: Tag) -> list[tuple[str, Tag]]:
    """Chapters of a page that has no table of contents: it is cut at its
    headings, of the highest level that occurs more than once."""
    container = flow_of(body)
    heads: list[Tag] = []
    for level in ("h1", "h2", "h3"):
        heads = [h for h in container.find_all(level) if h.get_text(strip=True)]
        if len(heads) >= 2:
            break
    else:
        whole = new_holder()
        for child in list(container.children):
            whole.append(child.extract())
        return [("", whole)]

    # The headings may all sit inside one box, with a page's own top and
    # bottom around it: go into the box, and keep what is around it.
    before: list = []
    after: list = []
    for _ in range(8):
        tops = {id(top_of(h, container)) for h in heads}
        only = top_of(heads[0], container)
        if len(tops) > 1 or only is None or only in heads:
            break
        kids = list(container.children)
        at = next(i for i, kid in enumerate(kids) if kid is only)
        before += kids[:at]
        after = kids[at + 1:] + after
        container = only

    starts = [(top, one_line(h.get_text(" "))) for h in heads
              if (top := top_of(h, container)) is not None]
    lead, pieces = cut(container, starts)
    for node in reversed(before):
        lead.insert(0, node.extract())
    last = pieces[-1][1] if pieces else lead
    for node in after:
        last.append(node.extract())
    return [("", lead)] + pieces


# ---------------------------------------------------------------------------
# what kind of file is it?
# ---------------------------------------------------------------------------

_HTML_START = re.compile(r"<(?:!doctype\s+html|html|head|body)\b")
_PICTURES = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".avif")


def _zip_kind(path: Path) -> str:
    try:
        with zipfile.ZipFile(path) as archive:
            names = [n for n in archive.namelist() if not n.endswith("/")]
            lower = [n.lower() for n in names]
            if "META-INF/container.xml" in names:
                return "epub"
            if "mimetype" in names and archive.read("mimetype")[:20] == b"application/epub+zip":
                return "epub"
            if "word/document.xml" in names:
                return "docx"
            if "mimetype" in names and archive.read("mimetype")[:39] == \
                    b"application/vnd.oasis.opendocument.text":
                return "odt"
            if any(n.endswith(".fb2") for n in lower):
                return "fb2"
            if lower and sum(n.endswith(_PICTURES) for n in lower) * 2 >= len(lower):
                return "comic"
    except ZIP_ERRORS:
        pass
    return "unknown"


def kind_of(path: Path, head: Optional[bytes] = None) -> str:
    """What ``path`` holds: one of :data:`BOOK_KINDS`, or a kind that is
    recognised but not read ("kfx", "pdf", "doc", "odt", "rtf", "acsm",
    "comic", "picture"), or "unknown".  ``head`` is the file's first bytes, for
    a caller that has them."""
    if head is None:
        try:
            with open(path, "rb") as fh:
                head = fh.read(4096)
        except OSError:
            return "unknown"
    if head[:2] == b"PK":
        return _zip_kind(path)
    if head.startswith(b"%PDF"):
        return "pdf"
    if head[60:68] in (b"BOOKMOBI", b"TEXtREAd"):
        return "kindle"
    if head.startswith((b"\xeaDRMION\xee", b"CONT\x02\x00", b"TPZ")):
        return "kfx"
    if head.startswith(b"\xd0\xcf\x11\xe0"):
        return "doc"
    if head.startswith(b"{\\rtf"):
        return "rtf"
    if head.startswith(b"Rar!") or head.startswith(b"7z\xbc\xaf\x27\x1c"):
        return "comic"
    if head.startswith((b"\xff\xd8\xff", b"\x89PNG", b"GIF8")) or head[8:12] == b"WEBP":
        return "picture"

    wide = head.startswith((b"\xff\xfe", b"\xfe\xff"))
    text = (head.decode("utf-16", "replace") if wide else head.decode("latin-1")).lower()
    if "<fulfillmenttoken" in text:
        return "acsm"
    if "<fictionbook" in text:
        return "fb2"
    name = path.name.lower()
    if b"\x00" in head and not wide:
        return "unknown"                # (not text of any kind)
    if _HTML_START.search(text) or name.endswith((".html", ".htm", ".xhtml")):
        return "html"
    if name.endswith((".md", ".markdown", ".mdown")):
        return "markdown"
    return "text"


def _why_not(kind: str, name: str) -> BookError:
    if kind == "acsm":
        return ProtectedBookError(
            f"{name} is not a book: it is a ticket for downloading one that is copy-protected "
            "(for Adobe Digital Editions). PSP-Journal cannot open protected books.")
    if kind == "kfx":
        return ProtectedBookError(
            f"{name} is a Kindle book in Amazon's protected format. PSP-Journal cannot open "
            "protected books.")
    if kind == "doc":
        return BookError(
            f"{name} is a Word document of the old kind (.doc), or one locked with a password. "
            "Save it from Word as .docx, without a password, and add that.")
    what = {"pdf": "a PDF", "rtf": "an RTF document", "odt": "an OpenDocument text",
            "comic": "an archive of pictures, not a book of text",
            "picture": "a picture"}.get(kind)
    if what:
        return BookError(f"{name} is {what}. {READS}")
    return BookError(f"PSP-Journal cannot tell what kind of file {name} is. {READS}")


# ---------------------------------------------------------------------------
# a web page
# ---------------------------------------------------------------------------

def html_book(markup: "str | bytes", source: str = "html") -> Work:
    """A saved web page, or any HTML document, as a book."""
    doc = make_soup(markup)
    work = Work(source=source)

    def said(*names: str) -> str:
        """What the page's <meta> lines say under one of these names."""
        for name in names:
            for meta in doc.find_all("meta"):
                if name in (str(meta.get("name", "")).lower(), str(meta.get("property", "")).lower()):
                    if one_line(meta.get("content")):
                        return one_line(meta.get("content"))
        return ""

    work.title = said("dc.title", "dcterms.title", "og:title") or (
        one_line(doc.title.get_text()) if doc.title is not None else "")
    author = said("author", "dc.creator", "dcterms.creator")
    if author:
        # a library's way of writing a name: "Carroll, Lewis, 1832-1898"
        author = re.sub(r",?\s*\d{3,4}\??\s*-\s*(?:\d{3,4}\??)?$", "", author)
        if author.count(",") == 1:
            author = " ".join(part.strip() for part in reversed(author.split(",")))
        work.authors = [author]
    if doc.html is not None and doc.html.get("lang"):
        work.meta["language"] = language_name(doc.html.get("lang"))
    work.skin_css = collect_css(doc)

    # the text itself, where the page marks it: without the site around it
    body: Tag = doc.body or doc
    for name in ("article", "main"):
        marked = body.find_all(name)
        if len(marked) == 1 and word_count(marked[0]) * 2 >= word_count(body):
            body = marked[0]
            break
    tidy(body)
    if not work.title:
        first = body.find("h1")
        work.title = one_line(first.get_text(" ")) if first is not None else ""
    work.chapters = [Chapter(number=n, title=title, body=part)
                     for n, (title, part) in enumerate(split_at_headings(body), 1)]
    return work


# ---------------------------------------------------------------------------
# making a book of what a format module found
# ---------------------------------------------------------------------------

def _key(text: str) -> str:
    """Text for comparing: lower case, words only."""
    return re.sub(r"[\W_]+", " ", text).casefold().strip()


def _contains(longer: str, shorter: str) -> bool:
    return bool(shorter) and f" {shorter} " in f" {longer} "


def _first_heading(body: Tag) -> Optional[Tag]:
    """The heading ``body`` begins with, if it begins with one."""
    for text in body.find_all(string=True):
        if type(text) is not NavigableString or not text.strip():
            continue
        for parent in text.parents:
            if parent is body:
                return None
            if parent.name in _HEADINGS:
                return parent
        return None
    return None


_BLOCKS = frozenset(("p", "div", "center", "blockquote", "section"))


def _strip_plain_title(chapter: Chapter) -> None:
    """The same for a book that marks no headings (an old Kindle book has
    none): the short paragraphs a chapter begins with are taken out while
    they spell its title, word for word and from its beginning."""
    assert chapter.body is not None
    left = _key(chapter.title).split()
    for _ in range(3):
        if not left:
            return
        block = None
        for text in chapter.body.find_all(string=True):
            if type(text) is NavigableString and text.strip():
                block = next((parent for parent in text.parents
                              if parent is chapter.body or parent.name in _BLOCKS), None)
                break
        if block is None or block is chapter.body:
            return
        said = _key(block.get_text(" ")).split()
        if not said or len(said) > 12 or left[:len(said)] != said:
            return
        block.decompose()
        left = left[len(said):]


def _strip_leading_title(chapter: Chapter) -> None:
    """The reader heads a chapter with its title; a chapter's own first heading
    that says the same is taken out, so that it is not there twice."""
    assert chapter.body is not None
    for _ in range(3):
        heading = _first_heading(chapter.body)
        if heading is None:
            _strip_plain_title(chapter)
            return
        head, title = _key(heading.get_text(" ")), _key(chapter.title)
        if not head or _contains(title, head):
            heading.decompose()         # says no more than the title does
        elif not title or _contains(head, title):
            chapter.title = one_line(heading.get_text(" "))     # says more: it is the title
            heading.decompose()
            return
        else:
            return


def _join(target: Tag, parts: list[Tag], at_start: bool) -> None:
    nodes = [node for part in parts for node in list(part.children)]
    if at_start:
        for node in reversed(nodes):
            target.insert(0, node.extract())
    else:
        for node in nodes:
            target.append(node.extract())


def _with_title(chapter: Chapter) -> Tag:
    """A short chapter's content, headed by its title when it does not show it."""
    assert chapter.body is not None
    if chapter.title and not _contains(_key(chapter.body.get_text(" ")), _key(chapter.title)):
        heading = new_holder()
        heading.name = "h2"
        heading.string = chapter.title
        chapter.body.insert(0, heading)
    return chapter.body


def _is_contents_page(part: Tag) -> bool:
    """A page that is little but links is the table of contents, printed:
    most of its words are links, or there is a link for every few words
    ("CHAPTER I." a link, "Down the Rabbit-Hole" beside it)."""
    links = [a for a in part.find_all("a") if a.get("href")]
    words = word_count(part)
    return len(links) >= 3 and words > 0 and (
        sum(word_count(a) for a in links) >= 0.6 * words or len(links) * 8 >= words)


def _fold(work: Work) -> list[Chapter]:
    """The chapters worth a place in the list of chapters.

    A chapter with no text is left out, and so is the printed table of
    contents.  One of a few words - a part's heading, a dedication - is put at
    the head of the chapter after it; except a title page, which only repeats
    what the reader shows anyway.
    """
    named = set(_key(work.title + " " + " ".join(work.authors)).split()) | {"by"}
    kept: list[Chapter] = []
    waiting: list[Chapter] = []
    for chapter in work.chapters:
        if chapter.body is None:
            continue
        said = _key(chapter.body.get_text(" ")).split()
        count = word_count(chapter.body)
        if count == 0 or _is_contents_page(chapter.body):
            continue
        if count < TINY:
            title_page = sum(w in named for w in said) >= 0.7 * len(said)
            if not title_page:
                waiting.append(chapter)
            continue
        # (before what waits is put in front of it: after, its own heading
        # would no longer be the first thing in it)
        _strip_leading_title(chapter)
        if waiting:
            _join(chapter.body, [_with_title(c) for c in waiting], at_start=True)
            notes = [c.end_notes for c in waiting if c.end_notes is not None]
            if notes:
                if chapter.end_notes is None:
                    chapter.end_notes = new_holder()
                _join(chapter.end_notes, notes, at_start=True)
            waiting = []
        kept.append(chapter)
    if waiting:
        if kept:
            assert kept[-1].body is not None
            _join(kept[-1].body, [_with_title(c) for c in waiting], at_start=False)
        else:                           # a book of nothing but short pieces: one chapter
            first = waiting[0]
            assert first.body is not None
            _join(first.body, [_with_title(c) for c in waiting[1:]], at_start=False)
            kept = [first]
    return kept


def _gather_notes(chapter: Chapter) -> None:
    """Footnotes marked as such (EPUB 3) go to the end of their chapter: the
    reader has no links to follow, and a note in mid-text interrupts it."""
    body = chapter.body
    assert body is not None
    notes = [el for el in body.find_all(True)
             if _NOTE_TYPES & set((el.get("epub:type") or "").split())
             and (el.name == "aside" or "footnote" in (el.get("epub:type") or "").split())]
    notes = [el for el in notes if not any(parent in notes for parent in el.parents)]
    if not notes or sum(word_count(el) for el in notes) * 2 >= word_count(body):
        return                          # none; or the chapter is the book's notes: left where they are
    if chapter.end_notes is None:
        chapter.end_notes = new_holder()
    for el in notes:
        chapter.end_notes.append(el.extract())


def _script_of(counts: "Counter[str]") -> str:
    names = Counter()
    for ch, n in counts.items():
        names[unicodedata.name(ch, "UNKNOWN").split()[0]] += n
    if names["HIRAGANA"] or names["KATAKANA"]:
        return "Japanese"
    if names["HANGUL"]:
        return "Korean"
    top = names.most_common(1)[0][0]
    return {"CJK": "Chinese", "UNKNOWN": "a script"}.get(top, top.capitalize())


def _refuse_unreadable(work: Work) -> None:
    """The reader's fonts have the Latin, Greek and Cyrillic alphabets.  A book
    in another script would be a book of question marks: better not to make it."""
    norm = Normalizer()
    letters = 0
    missing: Counter[str] = Counter()
    for chapter in work.chapters:
        assert chapter.body is not None
        for ch in unicodedata.normalize("NFC", chapter.body.get_text(" ")[:20000]):
            if ch.isalpha():
                letters += 1
                if not ch.isascii() and not norm.supported(ch):
                    missing[ch] += 1
        if letters > 100000:
            break
    if letters >= 50 and sum(missing.values()) * 2 > letters:
        raise UnreadableScriptError(
            f"“{work.title}” is written in {_script_of(missing)}, and the PSP reader has no font "
            "for that: its fonts have the Latin, Greek and Cyrillic alphabets.")


def finish(work: Work, name: str) -> Work:
    """Tidy what a format module found into a book.  ``name`` is the file's
    name without its ending, for a book that does not say what it is called."""
    work.title = one_line(work.title) or nice_name(name)
    work.authors = [a for a in (one_line(a) for a in work.authors) if a]
    chapters = _fold(work)
    if not chapters:
        raise BookError(f"No text was found in {name}.")
    for number, chapter in enumerate(chapters, 1):
        chapter.number = number
        chapter.title = one_line(chapter.title)
        _gather_notes(chapter)
    if len(chapters) > 1 and not chapters[0].title and any(c.title for c in chapters[1:]):
        chapters[0].title = work.title      # what stands before "Chapter I" is not chapter 1
    work.chapters = chapters
    if not work.authors:
        work.authors = ["Unknown author"]
    _refuse_unreadable(work)
    return work


def _read_whole(path: Path) -> bytes:
    try:
        if path.stat().st_size > MAX_TEXT_FILE:
            raise BookError(f"{path.name} is too large to be a book of text.")
        return path.read_bytes()
    except OSError as exc:
        raise BookError(f"Could not read {path.name}: {exc.strerror or exc}") from exc


def _fb2_bytes(path: Path) -> bytes:
    """A FictionBook file's bytes, out of its .zip when it is in one."""
    try:
        with open(path, "rb") as fh:
            zipped = fh.read(2) == b"PK"
        if not zipped:
            return _read_whole(path)
        with zipfile.ZipFile(path) as archive:
            for info in archive.infolist():
                if info.filename.lower().endswith(".fb2"):
                    if info.file_size > MAX_TEXT_FILE:
                        raise BookError(f"{path.name} is too large to be a book of text.")
                    return archive.read(info)
    except ZIP_ERRORS as exc:
        raise BookError(f"{path.name} is damaged: it cannot be unpacked ({exc}).") from exc
    raise BookError(f"No book was found in {path.name}.")


def read_book(path: Path, kind: Optional[str] = None) -> Work:
    """Read the book in ``path``.

    Raises :class:`BookError` with a message fit to show:
    :class:`ProtectedBookError` for a book with copy protection,
    :class:`UnreadableScriptError` for one in a script the reader cannot draw.
    """
    path = Path(path)
    kind = kind or kind_of(path)
    if kind == "epub":
        from .epub import read_epub
        work = read_epub(path)
    elif kind == "kindle":
        from .kindle import read_kindle
        work = read_kindle(path)
    elif kind == "fb2":
        from .fb2 import read_fb2
        work = read_fb2(_fb2_bytes(path))
    elif kind == "docx":
        from .word import read_docx
        work = read_docx(path)
    elif kind == "html":
        work = html_book(_read_whole(path))
    elif kind == "markdown":
        from .plaintext import read_markdown
        work = read_markdown(decode_text(_read_whole(path)))
    elif kind == "text":
        from .plaintext import read_text
        work = read_text(decode_text(_read_whole(path)))
    else:
        raise _why_not(kind, path.name)
    name = path.name
    for ending in (".kepub.epub", ".fb2.zip"):
        if name.lower().endswith(ending):
            name = name[:-len(ending)]
            break
    else:
        name = path.stem
    return finish(work, name)
