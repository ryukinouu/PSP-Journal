"""FictionBook (FB2) books as a :class:`pspjournal.ao3.Work`.

An FB2 book is one XML file.  ``<description>`` says what the book is,
``<body>`` holds the text as ``<section>``s inside each other (parts, then
chapters), a second ``<body name="notes">`` holds the footnotes, and
``<binary>`` the pictures.

The innermost sections that have text are the chapters.  A section that only
holds other sections is a part: its title heads the first chapter inside it.
A footnote is printed after the chapter that refers to it.
"""

from __future__ import annotations

import codecs
import re
from html import escape
from typing import Optional

from bs4.element import NavigableString, Tag

from .ao3 import Chapter, Work
from .ebook import BookError, language_name, make_soup, new_holder, one_line

__all__ = ["read_fb2"]

_DECLARED = re.compile(rb"""<\?xml[^>]*?encoding\s*=\s*["']([\w.:-]+)["']""")
_BINARY = re.compile(r"<binary\b.*?</binary\s*>", re.S | re.I)
# <title> and <style> mean something else to an HTML parser, which is what
# reads the file (it forgives what an XML parser would not)
_RENAMED = re.compile(r"<(/?)(title|style)(?=[\s>/])", re.I)
_NOTE_BODIES = ("notes", "comments", "footnotes")
_INLINE = {"emphasis": "em", "strong": "strong", "strikethrough": "s", "sub": "sub",
           "sup": "sup", "code": "code"}
_SKIPPED_IN_CHAPTER = ("fbtitle",)


def _decode(data: bytes) -> str:
    for mark, encoding in ((b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe", "utf-16"),
                           (b"\xfe\xff", "utf-16")):
        if data.startswith(mark):
            return data.decode(encoding, "replace")
    declared = _DECLARED.search(data[:400])
    encoding = declared.group(1).decode("ascii") if declared else "utf-8"
    try:
        codecs.lookup(encoding)
    except LookupError:
        encoding = "utf-8"
    return data.decode(encoding, "replace")


def _holder(html: str) -> Tag:
    holder = new_holder()
    for child in list(make_soup(html).children):
        holder.append(child.extract())
    return holder


def _title_of(section: Tag) -> str:
    title = section.find("fbtitle", recursive=False)
    if title is None:
        return ""
    parts = [one_line(p.get_text(" ")) for p in title.find_all("p")] or [one_line(title.get_text(" "))]
    parts = [p for p in parts if p]
    # "Chapter 1" and "The Beginning" on two lines are "Chapter 1: The Beginning"
    return ": ".join([p.rstrip(".:") for p in parts[:-1]] + parts[-1:])


class _Maker:
    """Turns FB2's elements into the HTML the converter knows."""

    def __init__(self, notes: dict[str, Tag], track: bool = True) -> None:
        self.notes = notes
        self.track = track
        self.used: list[str] = []       # the notes referred to, in order

    def inline(self, node: Tag) -> str:
        out: list[str] = []
        for child in node.children:
            if isinstance(child, NavigableString):
                if type(child) is NavigableString:
                    out.append(escape(str(child), quote=False))
            elif child.name in _INLINE:
                tag = _INLINE[child.name]
                out.append(f"<{tag}>{self.inline(child)}</{tag}>")
            elif child.name == "a":
                out.append(self._link(child))
            elif child.name == "empty-line":
                out.append("<br>")
            elif child.name != "image":
                out.append(self.inline(child))
        return "".join(out)

    def _link(self, link: Tag) -> str:
        href = next((str(v) for k, v in link.attrs.items() if k.split(":")[-1] == "href"), "")
        target = href[1:] if href.startswith("#") else ""
        if target in self.notes or link.get("type") == "note":
            if self.track and target in self.notes and target not in self.used:
                self.used.append(target)
            text = one_line(link.get_text())
            if text and not text.startswith(("[", "(")):
                text = f"[{text}]"
            return escape(text, quote=False)
        return self.inline(link)

    def block(self, node: Tag) -> str:
        name = node.name
        if name == "p":
            return f"<p>{self.inline(node)}</p>"
        if name == "empty-line":
            return "<p><br></p>"
        if name in ("subtitle", "fbtitle"):
            return f"<h3>{self.inline(node)}</h3>" if node.get_text(strip=True) else ""
        if name in ("epigraph", "cite"):
            return f"<blockquote>{self.blocks(node)}</blockquote>"
        if name == "text-author":
            return f'<p style="text-align: right"><em>{self.inline(node)}</em></p>'
        if name == "stanza":
            lines = [self.inline(v) for v in node.find_all("v", recursive=False)]
            heads = "".join(self.block(c) for c in node.find_all(("fbtitle", "subtitle"), recursive=False))
            return heads + (f"<p>{'<br>'.join(lines)}</p>" if lines else "")
        if name in ("poem", "section", "annotation"):
            return self.blocks(node)
        if name == "table":
            rows = ("<tr>" + "".join(f"<td>{self.inline(cell)}</td>" for cell in row.find_all(("td", "th")))
                    + "</tr>" for row in node.find_all("tr"))
            return f"<table>{''.join(rows)}</table>"
        if name == "image":
            return ""
        return f"<p>{self.inline(node)}</p>" if node.get_text(strip=True) else ""

    def blocks(self, node: Tag, skip: tuple[str, ...] = ()) -> str:
        return "".join(self.block(child) for child in node.children
                       if isinstance(child, Tag) and child.name not in skip)


def _describe(root: Tag, work: Work, maker: _Maker) -> None:
    info = root.find("title-info")
    if info is None:
        return
    title = info.find("book-title")
    work.title = one_line(title.get_text(" ")) if title is not None else ""
    for author in info.find_all("author", recursive=False):
        parts = [one_line(part.get_text(" ")) for part in
                 (author.find(name) for name in ("first-name", "middle-name", "last-name"))
                 if part is not None]
        nickname = author.find("nickname")
        name = " ".join(p for p in parts if p) or (
            one_line(nickname.get_text(" ")) if nickname is not None else "")
        if name:
            work.authors.append(name)
    annotation = info.find("annotation")
    if annotation is not None and annotation.get_text(strip=True):
        work.summary = _holder(maker.blocks(annotation))
    language = info.find("lang")
    if language is not None and one_line(language.get_text()):
        work.meta["language"] = language_name(language.get_text())
    date = info.find("date")
    if date is not None and (one_line(date.get_text()) or date.get("value")):
        work.meta["published"] = one_line(date.get_text()) or str(date.get("value"))
    sequence = info.find("sequence")
    if sequence is not None and one_line(sequence.get("name")):
        number = one_line(sequence.get("number"))
        work.meta["series"] = one_line(sequence.get("name")) + (f" #{number}" if number else "")
    publisher = root.find("publish-info")
    publisher = publisher.find("publisher") if publisher is not None else None
    if publisher is not None and one_line(publisher.get_text()):
        work.meta["publisher"] = one_line(publisher.get_text())


def _notes_html(used: list[str], notes: dict[str, Tag]) -> str:
    out: list[str] = []
    plain = _Maker(notes, track=False)
    for number, ident in enumerate(used, 1):
        section = notes[ident]
        label = _title_of(section) or str(number)
        if not label.startswith(("[", "(")):
            label = f"[{label}]"
        text = plain.blocks(section, skip=_SKIPPED_IN_CHAPTER)
        mark = f"<strong>{escape(label, quote=False)}</strong> "
        out.append(text.replace("<p>", "<p>" + mark, 1) if text.startswith("<p>") else f"<p>{mark}</p>{text}")
    return "".join(out)


def read_fb2(data: bytes) -> Work:
    """Read a FictionBook file's bytes."""
    doc = make_soup(_RENAMED.sub(r"<\1fb\2", _BINARY.sub("", _decode(data))))
    root = doc.find("fictionbook")
    if root is None:
        raise BookError("This is not a FictionBook (FB2) file.")
    bodies = root.find_all("body", recursive=False) or root.find_all("body")
    main: Optional[Tag] = next(
        (b for b in bodies if one_line(b.get("name")).lower() not in _NOTE_BODIES), None)
    notes: dict[str, Tag] = {}
    for body in bodies:
        if body is not main:
            for section in body.find_all("section"):
                if section.get("id"):
                    notes.setdefault(str(section["id"]), section)

    work = Work(source="fb2", title="")
    _describe(root, work, _Maker(notes, track=False))
    if main is None:
        return work                     # (no text: the caller says so)

    chapters: list[Chapter] = []
    parts: list[str] = []               # titles of the parts the next chapter opens

    def chapter(title: str, html: str, maker: _Maker) -> None:
        opening = "".join(f"<h2>{escape(part, quote=False)}</h2>" for part in parts)
        parts.clear()
        made = Chapter(number=len(chapters) + 1, title=title, body=_holder(opening + html))
        if maker.used:
            made.end_notes = _holder(_notes_html(maker.used, notes))
        chapters.append(made)

    def walk(section: Tag) -> None:
        title = _title_of(section)
        inside = section.find_all("section", recursive=False)
        own = any(isinstance(c, Tag) and c.name not in ("fbtitle", "section", "image", "epigraph")
                  and c.get_text(strip=True) for c in section.children)
        if inside and not own:
            if title:
                parts.append(title)
            for sub in inside:
                walk(sub)
        else:
            maker = _Maker(notes)
            chapter(title, maker.blocks(section, skip=_SKIPPED_IN_CHAPTER), maker)

    sections = main.find_all("section", recursive=False)
    maker = _Maker(notes)
    if not sections:
        chapter("", maker.blocks(main, skip=_SKIPPED_IN_CHAPTER), maker)
    else:
        front = maker.blocks(main, skip=("fbtitle", "section"))
        if front:
            chapter("", front, maker)
        for section in sections:
            walk(section)
    work.chapters = chapters
    return work
