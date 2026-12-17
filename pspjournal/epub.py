"""EPUB 2 and EPUB 3 books (Kobo's .kepub.epub too) as a :class:`pspjournal.ao3.Work`.

An EPUB is a zip: ``META-INF/container.xml`` names the package file (.opf),
which lists every file (the manifest), the order to read them in (the spine)
and what the book is (the metadata).  The table of contents is a page of its
own: ``nav`` in EPUB 3, the NCX file in EPUB 2.

The chapters here are the table of contents' entries: the spine is cut at the
places they point to.  A book with no table of contents gets a chapter for
each file of its spine.
"""

from __future__ import annotations

import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Optional
from urllib.parse import unquote

from bs4.element import Tag

from .ao3 import Chapter, Work
from .ebook import (ZIP_ERRORS, BookError, ProtectedBookError, collect_css, cut, flow_of,
                    language_name, make_soup, new_holder, one_line, split_at_headings, tidy,
                    top_of, word_count)

__all__ = ["read_epub"]

MAX_FILE = 32 * 1024 * 1024         # one page of a book is never this large
MAX_TOTAL = 256 * 1024 * 1024       # nor all of its pages together
MAX_CSS = 2 * 1024 * 1024

# Fonts may be scrambled so that they are of no use outside the book.  That is
# not protection of the book: the text is as readable as in any other.
_FONT_SCRAMBLING = frozenset(("http://www.idpf.org/2008/embedding",
                              "http://ns.adobe.com/pdf/enc#RC"))
_PAGE_TYPES = ("application/xhtml+xml", "text/html", "application/x-dtbook+xml")
_BARE_AMPERSAND = re.compile(r"&(?!(?:amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)")


class _Book:
    """The zip, read with care: by exact name or without regard to case, never
    more than a book could hold, and with the zip's own errors made readable."""

    def __init__(self, path: Path, name: str = "") -> None:
        self.name = name or path.name
        try:
            self.zip = zipfile.ZipFile(path)
        except ZIP_ERRORS as exc:
            raise BookError(f"{self.name} is damaged, or not an EPUB: {exc}") from exc
        self.infos = {info.filename: info for info in self.zip.infolist()}
        self._lower = {name.lower(): name for name in self.infos}
        self._read = 0

    def find(self, name: str) -> Optional[str]:
        return name if name in self.infos else self._lower.get(name.lower())

    def read(self, name: str) -> bytes:
        found = self.find(name)
        if found is None:
            raise BookError(f"{self.name} is damaged: it has no {name}.")
        info = self.infos[found]
        self._read += info.file_size
        if info.file_size > MAX_FILE or self._read > MAX_TOTAL:
            raise BookError(f"{self.name} is too large to be a book of text.")
        try:
            return self.zip.read(info)
        except ZIP_ERRORS as exc:
            raise BookError(f"{self.name} is damaged: {found} cannot be read ({exc}).") from exc

    def close(self) -> None:
        self.zip.close()


def _xml(data: bytes) -> ET.Element:
    """Parse one of the book's XML files; names lose their namespaces
    (``dc:title`` and ``opf:role`` are ``title`` and ``role``)."""
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        # the commonest fault: a bare "&" in a title
        root = ET.fromstring(_BARE_AMPERSAND.sub("&amp;", data.decode("utf-8", "replace")))
    for el in root.iter():
        if isinstance(el.tag, str) and "}" in el.tag:
            el.tag = el.tag.rsplit("}", 1)[1]
        for key in [k for k in el.attrib if "}" in k]:
            el.attrib[key.rsplit("}", 1)[1]] = el.attrib.pop(key)
    return root


def _refuse_protected(book: _Book) -> None:
    protected = book.find("META-INF/license.lcpl") is not None
    encryption = book.find("META-INF/encryption.xml")
    if encryption is not None and not protected:
        try:
            methods = [el.get("Algorithm", "") for el in _xml(book.read(encryption)).iter("EncryptionMethod")]
            protected = any(method not in _FONT_SCRAMBLING for method in methods)
        except ET.ParseError:
            protected = True            # it says something is encrypted and cannot say what
    if protected:
        raise ProtectedBookError(
            f"{book.name} is copy-protected (DRM). PSP-Journal cannot open protected books, "
            "and does not remove the protection.")


def _package(book: _Book) -> tuple[str, ET.Element]:
    """The package file's name and its contents."""
    name = None
    container = book.find("META-INF/container.xml")
    try:
        if container is not None:
            for rootfile in _xml(book.read(container)).iter("rootfile"):
                name = book.find(unquote(rootfile.get("full-path", "")))
                if name:
                    break
        if name is None:                # no container: any .opf will do
            name = next((n for n in book.infos if n.lower().endswith(".opf")), None)
        if name is None:
            raise BookError(f"{book.name} is damaged, or not an EPUB: it does not say where "
                            "its list of contents is.")
        return name, _xml(book.read(name))
    except ET.ParseError as exc:
        raise BookError(f"{book.name} is damaged: its list of contents cannot be read ({exc}).") from exc


def _resolve(base: str, href: str) -> tuple[str, str]:
    """The file and the place in it that ``href``, found in file ``base``, means."""
    path, _, fragment = href.partition("#")
    path = unquote(path)
    full = posixpath.normpath(posixpath.join(posixpath.dirname(base), path)) if path else base
    return full, unquote(fragment)


def _metadata(package: ET.Element, work: Work) -> bool:
    """Fill in what the book says about itself.  True if it is a book of fixed
    pages (pictures of pages), not of text."""
    metadata = package.find("metadata")
    if metadata is None:
        return False
    refined: dict[tuple[str, str], str] = {}        # (what it refines, property) -> value
    named: dict[str, str] = {}                      # <meta name=... content=...>
    fixed = False
    collections: list[tuple[str, str]] = []         # (id, name)
    for meta in metadata.iter("meta"):
        prop, text = meta.get("property", ""), one_line(meta.text)
        if meta.get("name"):
            named[meta.get("name", "").lower()] = one_line(meta.get("content"))
        if meta.get("refines"):
            refined[(meta.get("refines", "").lstrip("#"), prop)] = text
        elif prop == "rendition:layout" and text == "pre-paginated":
            fixed = True
        elif prop == "belongs-to-collection" and text:
            collections.append((meta.get("id", ""), text))
    if named.get("fixed-layout") == "true":
        fixed = True

    titles = [(el.get("id", ""), one_line(el.text)) for el in metadata.iter("title") if one_line(el.text)]
    main = [text for ident, text in titles if refined.get((ident, "title-type")) == "main"]
    work.title = (main or [text for _, text in titles] or [""])[0]

    creators = [(el.get("role") or refined.get((el.get("id", ""), "role"), ""), one_line(el.text))
                for el in metadata.iter("creator") if one_line(el.text)]
    work.authors = [name for role, name in creators if role in ("", "aut")] or [n for _, n in creators]

    description = next((el.text for el in metadata.iter("description") if one_line(el.text)), None)
    if description:
        # (a description is often a piece of HTML in its own right)
        summary = new_holder()
        if "<" in description:
            for child in list(make_soup(description).children):
                summary.append(child.extract())
        else:
            paragraph = new_holder()
            paragraph.name = "p"
            paragraph.string = one_line(description)
            summary.append(paragraph)
        work.summary = summary

    language = next((one_line(el.text) for el in metadata.iter("language") if one_line(el.text)), "")
    if language:
        work.meta["language"] = language_name(language)
    publisher = next((one_line(el.text) for el in metadata.iter("publisher") if one_line(el.text)), "")
    if publisher:
        work.meta["publisher"] = publisher
    dates = [(el.get("event", ""), one_line(el.text)) for el in metadata.iter("date") if one_line(el.text)]
    published = [d for event, d in dates if event == "publication"] or [d for _, d in dates]
    if published:
        work.meta["published"] = published[0].split("T")[0]

    series, position = named.get("calibre:series", ""), named.get("calibre:series_index", "")
    if collections:
        ident, series = collections[0]
        position = refined.get((ident, "group-position"), "")
    if series:
        position = re.sub(r"\.0+$", "", position)
        work.meta["series"] = f"{series} #{position}" if position else series
    return fixed


def _contents(book: _Book, package_name: str, package: ET.Element,
              items: dict[str, tuple[str, str, str]]) -> list[tuple[str, str, str]]:
    """The table of contents: (file, place in the file, name) for each entry."""
    entries: list[tuple[str, str, str]] = []

    nav = next((path for path, _, properties in items.values() if "nav" in properties.split()), None)
    if nav is not None and book.find(nav):
        doc = make_soup(book.read(nav))
        lists = doc.find_all("nav")
        chosen = next((n for n in lists if "toc" in (n.get("epub:type") or "").split()
                       or n.get("role") == "doc-toc"), lists[0] if lists else None)
        for link in (chosen.find_all("a") if chosen is not None else []):
            name = one_line(link.get_text(" "))
            if link.get("href") and name:
                entries.append((*_resolve(nav, link["href"]), name))

    if not entries:
        spine = package.find("spine")
        ncx = items.get(spine.get("toc", "") if spine is not None else "", ("", "", ""))[0] or next(
            (path for path, kind, _ in items.values() if kind == "application/x-dtbncx+xml"), "")
        if ncx and book.find(ncx):
            try:
                for point in _xml(book.read(ncx)).iter("navPoint"):
                    label, content = point.find("navLabel"), point.find("content")
                    name = one_line("".join(label.itertext())) if label is not None else ""
                    if content is not None and content.get("src") and name:
                        entries.append((*_resolve(ncx, content.get("src", "")), name))
            except ET.ParseError:
                pass                    # a broken contents file: the spine's files are the chapters

    seen: set[tuple[str, str]] = set()
    unique = []
    for path, place, name in entries:
        if (path, place) not in seen:
            seen.add((path, place))
            unique.append((path, place, name))
    return unique


def _mark_note_links(body: Tag) -> None:
    """A link to a footnote reads "[3]": with no link to follow, the brackets
    are what says it is a note's number."""
    for link in body.find_all("a"):
        if "noteref" in (link.get("epub:type") or "").split() or link.get("role") == "doc-noteref":
            text = one_line(link.get_text())
            if text and not text.startswith(("[", "(")):
                link.clear()
                link.append(f"[{text}]")


def _pieces(body: Tag, marks: list[tuple[str, str]]) -> tuple[Tag, list[tuple[str, Tag]]]:
    """Cut one file of the spine at the places the contents point to in it.
    Returns what comes before the first of them, and the pieces."""
    container = flow_of(body)
    starts: list[tuple[Tag, str]] = []
    from_top: Optional[str] = None
    for place, name in marks:
        target = None
        if place:
            target = body.find(id=place) or body.find(attrs={"name": place})
        top = top_of(target, container) if target is not None else None
        if top is None:
            # the entry points at the file, or at a place that is not in it
            from_top = from_top or name
        else:
            starts.append((top, name))
    if from_top is not None:
        first = next((c for c in container.children if isinstance(c, Tag) or str(c).strip()), None)
        if first is None:
            return new_holder(), [(from_top, new_holder())]
        if not any(top is first for top, _ in starts):
            if not isinstance(first, Tag):      # loose text: give it something to start at
                wrapper = new_holder()
                first.replace_with(wrapper)
                wrapper.append(first)
                first = wrapper
            starts.insert(0, (first, from_top))
    return cut(container, starts)


def read_epub(path: Path, name: str = "") -> Work:
    """Read an EPUB.  Raises :class:`pspjournal.ebook.BookError` when it is
    protected, damaged, or a book of pictures.  ``name`` is what to call the
    book in such a message, when the file's own name would mean nothing."""
    book = _Book(Path(path), name)
    try:
        return _read(book)
    finally:
        book.close()


def _read(book: _Book) -> Work:
    _refuse_protected(book)
    package_name, package = _package(book)
    work = Work(source="epub", title="")
    fixed = _metadata(package, work)

    # the manifest: id -> (file, kind, properties)
    items: dict[str, tuple[str, str, str]] = {}
    manifest = package.find("manifest")
    for item in (manifest.iter("item") if manifest is not None else []):
        if item.get("id") and item.get("href"):
            items[item.get("id", "")] = (_resolve(package_name, item.get("href", ""))[0],
                                         item.get("media-type", ""), item.get("properties", ""))

    # the spine: the files in reading order, the ones marked as asides last
    pages: list[str] = []
    asides: list[str] = []
    spine = package.find("spine")
    for ref in (spine.iter("itemref") if spine is not None else []):
        path, kind, _ = items.get(ref.get("idref", ""), ("", "", ""))
        if path and (kind in _PAGE_TYPES or path.lower().endswith((".xhtml", ".html", ".htm"))):
            (asides if ref.get("linear") == "no" else pages).append(path)
    pages += asides
    if not pages:
        raise BookError(f"{book.name} is damaged: it does not say which pages it has.")

    marks: dict[str, list[tuple[str, str]]] = {}
    for path, place, name in _contents(book, package_name, package, items):
        marks.setdefault(path, []).append((place, name))
    has_contents = any(path in marks for path in pages)

    css: list[str] = []
    for path, kind, _ in items.values():
        found = book.find(path)
        if kind == "text/css" and found and book.infos[found].file_size <= MAX_CSS:
            css.append(book.read(found).decode("utf-8", "replace"))
    chapters: list[tuple[str, Tag]] = []
    pictures = 0
    for path in pages:
        if book.find(path) is None:
            continue                    # listed, but not in the zip: the rest is still a book
        doc = make_soup(book.read(path))
        style = collect_css(doc)
        if style and style not in css:
            css.append(style)
        body: Tag = doc.body or doc
        pictures += len(body.find_all(("img", "image")))
        tidy(body)
        _mark_note_links(body)

        if not has_contents and len(pages) == 1:
            # one long page and no table of contents (an old Kindle book can
            # be so): its headings part it
            chapters += split_at_headings(body)
            continue
        if not has_contents:
            holder = new_holder()
            for child in list(flow_of(body).children):
                holder.append(child.extract())
            chapters.append(("", holder))
            continue
        lead, pieces = _pieces(body, marks.get(path, []))
        if word_count(lead) or lead.find("img") is not None:
            if chapters:                # it goes on from the file before
                for child in list(lead.children):
                    chapters[-1][1].append(child.extract())
            else:
                chapters.append(("", lead))
        chapters += pieces

    if fixed or (pictures >= 10 and sum(word_count(part) for _, part in chapters) < 20 * pictures):
        raise BookError(f"{book.name} is a book of pictures, not of text. PSP-Journal reads "
                        "EPUB books that are text.")

    work.chapters = [Chapter(number=n, title=title, body=part)
                     for n, (title, part) in enumerate(chapters, 1)]
    work.skin_css = "\n".join(css)[:MAX_CSS]
    return work
