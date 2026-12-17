"""Plain text and Markdown files as a :class:`pspjournal.ao3.Work`.

A text file has no marks for paragraphs or chapters, so both are told from
how it is laid out:

  * lines broken at a fixed width, with empty lines between paragraphs (the
    usual way, and Project Gutenberg's): the lines of a paragraph are joined;
  * the same without empty lines, a new paragraph beginning with a space or
    a tab;
  * one long line for each paragraph.

A chapter begins at a line that stands alone and reads like a heading:
"Chapter 4", "PART TWO", "Letter 3: To Mrs. Saville", "XII", "Epilogue".

Markdown says all of this itself; the common part of it is understood here.
"""

from __future__ import annotations

import re
from html import escape

from .ao3 import Chapter, Work
from .ebook import html_book, make_soup, new_holder, one_line

__all__ = ["read_text", "read_markdown", "markdown_to_html"]

WRAPPED = 100           # lines longer than this were not broken at a fixed width

_NUMBER_WORD = (r"one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|"
                r"fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|"
                r"first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|last")
# "chapter", "part", "book" and their like in the languages the reader has
# letters for
_DIVISION = (r"chapter|part|book|volume|act|scene|letter|canto|section|"
             r"chapitre|partie|livre|tome|acte|scène|lettre|"                    # French
             r"kapitel|teil|buch|band|akt|szene|brief|"                          # German
             r"cap[ií]tulo|parte|libro|livro|tomo|acto|ato|escena|cena|carta|"   # Spanish, Portuguese
             r"capitolo|atto|scena|lettera|"                                     # Italian
             r"hoofdstuk|deel|boek|"                                             # Dutch
             r"rozdzia[łl]|cz[ęe][śs][ćc]|ksi[ęe]ga|tom|"                        # Polish
             r"kapitola|[čc]ást|kniha|del|bok|"                                  # Czech, Swedish, Norwegian
             r"глава|часть|книга|том|акт|сцена|письмо|"                          # Russian
             r"розділ|частина|"                                                  # Ukrainian
             r"κεφ[άα]λαιο|μ[έε]ρος")                                            # Greek
_NUMBERED = re.compile(
    rf"^(?:{_DIVISION})\s+"
    rf"(?:\d+|[ivxlcdm]+|(?:{_NUMBER_WORD})(?:[- ](?:{_NUMBER_WORD}))?)\b"
    rf"(?:\s*[:.\-–—]\s*\S.*|\s+\S.*|\.)?$", re.I)
# "1. Kapitel", "II. Teil": the number first
_NUMBER_FIRST = re.compile(
    rf"^(?:\d{{1,3}}|[ivxlcdm]+)\.?\s+(?:kapitel|teil|buch|band|fejezet|rész|luku|osa|bölüm|"
    rf"kapitola|rozdzia[łl]|poglavlje)\b(?:\s*[:.\-–—]\s*\S.*|\.)?$", re.I)
_NAMED = re.compile(
    r"^(?:prologue|epilogue|preface|foreword|introduction|afterword|interlude|appendix|"
    r"préface|épilogue|avant-propos|postface|"
    r"prolog|epilog|vorwort|nachwort|einleitung|"
    r"pr[óo]logo|ep[íi]logo|prefacio|pref[áa]cio|introducci[óo]n|introdução|"
    r"prefazione|introduzione|proloog|voorwoord|nawoord|inleiding|"
    r"wst[ęe]p|przedmowa|pos[łl]owie|"
    r"пролог|эпилог|предисловие|послесловие|введение|вступление|"
    r"πρ[όο]λογος|επ[ίι]λογος)"
    r"(?:\s*[:.\-–—]\s*\S.*|\s+[\divxlcdm]+)?\.?$", re.I)
_ROMAN = re.compile(r"^(?=[IVXLCDM])M{0,3}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})\.?$")
_ARABIC = re.compile(r"^\d{1,3}\.?$")
_BREAK = re.compile(r"^(?:[*~#=_\-•·]\s*){3,}$")
_UNDERLINED = re.compile(r"(?<![\w_])_(?=\S)([^_\n]{1,300}?)(?<=\S)_(?![\w_])")
_SAYS = re.compile(r"^\s*(title|author)\s*:\s*(\S.*)$", re.I)


def is_heading(line: str) -> bool:
    """Does a line that stands alone read like the heading of a chapter?"""
    line = line.strip()
    if not line or len(line) > 90 or line.endswith((",", ";")):
        return False
    if line.endswith(".") and len(line.split()) > 6:
        return False                    # a sentence that happens to begin "Part two of..."
    return bool(_NUMBERED.match(line) or _NUMBER_FIRST.match(line) or _NAMED.match(line)
                or _ROMAN.match(line) or _ARABIC.match(line))


def _names(line: str) -> bool:
    """Could this line, under a heading, be the chapter's name?"""
    return (0 < len(line) <= 60 and line[:1].isupper()
            and not line.endswith((".", "!", "?", ",", ";", ":", '"', "”")))


def _paragraphs(lines: list[str]) -> tuple[list[list[str]], int, bool]:
    """The file's paragraphs, each as its lines; the width its lines were
    broken at; and whether empty lines are what parts the paragraphs."""
    lengths = sorted(len(line.strip()) for line in lines if line.strip())
    if not lengths:
        return [], 0, False
    width = lengths[min(len(lengths) - 1, int(len(lengths) * 0.9))]
    if width > WRAPPED:
        return [[line.strip()] for line in lines if line.strip()], width, False

    # runs of lines with empty lines between them
    groups: list[list[str]] = []
    fresh = True
    for line in lines:
        if not line.strip():
            fresh = True
        elif fresh:
            groups.append([line])
            fresh = False
        else:
            groups[-1].append(line)
    indented = sum(1 for group in groups for line in group if line[:1] in (" ", "\t"))
    if indented <= len(groups):
        return [[line.strip() for line in group] for group in groups], width, True

    # more lines begin with a space than there are runs: that is what begins
    # a paragraph here (an empty line still ends one)
    blocks: list[list[str]] = []
    for group in groups:
        for at, line in enumerate(group):
            if at == 0 or line[:1] in (" ", "\t"):
                blocks.append([line.strip()])
            else:
                blocks[-1].append(line.strip())
    return blocks, width, False


def _inline(text: str) -> str:
    return _UNDERLINED.sub(r"<em>\1</em>", escape(text, quote=False))


def _html(block: list[str], width: int) -> str:
    if len(block) == 1 and _BREAK.match(block[0]):
        return "<hr>"
    if len(block) > 1 and any(len(line) < 0.55 * width for line in block[:-1]):
        # lines that stop short of the margin were broken on purpose: verse,
        # an address, a list
        return "<p>" + "<br>".join(_inline(line) for line in block) + "</p>"
    return "<p>" + _inline(" ".join(block)) + "</p>"


def read_text(text: str) -> Work:
    """A plain text file as a book."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x0c", "\n\n")
    lines = [line.rstrip() for line in text.split("\n")]
    work = Work(source="text", title="")
    for at, line in enumerate(lines[:80]):      # "Title: ..." and "Author: ..." near the top
        says = _SAYS.match(line)
        if says and says.group(1).lower() == "title" and not work.title:
            work.title = one_line(says.group(2))
        elif says and says.group(1).lower() == "author" and not work.authors:
            work.authors = [one_line(says.group(2))]
        else:
            continue
        lines[at] = ""                  # said once, by the reader: not again in the text

    blocks, width, parted = _paragraphs(lines)
    # a heading stands alone, or with its chapter's name on the line under it:
    # "CHAPTER I." / "Down the Rabbit-Hole"
    heads = {i: block[0].strip() if len(block) == 1
             else f"{block[0].strip().rstrip('.:')}: {block[1]}"
             for i, block in enumerate(blocks)
             if is_heading(block[0]) and (len(block) == 1 or len(block) == 2 and _names(block[1]))}
    if len(heads) < 2:
        heads = {}                      # one such line is not a book's chapters

    pieces: list[tuple[str, list[list[str]]]] = [("", [])]
    skip = -1
    for i, block in enumerate(blocks):
        if i == skip:
            continue
        if i in heads:
            title = heads[i]
            # ... or with an empty line between the two
            following = blocks[i + 1] if i + 1 < len(blocks) else None
            after = blocks[i + 2] if i + 2 < len(blocks) else None
            if (parted and len(block) == 1 and following is not None and after is not None
                    and len(following) == 1 and i + 1 not in heads and _names(following[0])
                    and (len(after) > 1 or len(after[0]) > 80)):
                title = f"{title.rstrip('.:')}: {following[0]}"
                skip = i + 1
            pieces.append((title, []))
        else:
            pieces[-1][1].append(block)

    for number, (title, parts) in enumerate(pieces, 1):
        body = new_holder()
        for child in list(make_soup("".join(_html(block, width) for block in parts)).children):
            body.append(child.extract())
        work.chapters.append(Chapter(number=number, title=title, body=body))
    return work


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------

_FRONT = re.compile(r"\A---[ \t]*\n(.*?)\n(?:---|\.\.\.)[ \t]*(?:\n|\Z)", re.S)
_FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
_ATX = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_SETEXT = re.compile(r"^\s{0,3}(=+|-+)\s*$")
_RULE = re.compile(r"^\s{0,3}([-*_])(?:\s*\1){2,}\s*$")
_ITEM = re.compile(r"^\s{0,3}([-*+]|\d{1,9}[.)])\s+(.*)$")


def _md_inline(text: str) -> str:
    kept: list[str] = []

    def keep(html: str) -> str:
        kept.append(html)
        return f"\x00{len(kept) - 1}\x00"

    text = re.sub(r"(`+)(.+?)\1", lambda m: keep("<code>" + escape(m.group(2), quote=False) + "</code>"),
                  text, flags=re.S)
    text = re.sub(r"<((?:https?://|mailto:)[^<>\s]+)>", r"\1", text)
    text = re.sub(r"</?[A-Za-z][^<>]*>", lambda m: keep(m.group(0)), text)     # HTML written out
    text = re.sub(r"\\([\\`*_{}\[\]()#+\-.!>~|])", lambda m: keep(escape(m.group(1), quote=False)), text)
    text = escape(text, quote=False)
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)",
                  lambda m: keep('<img alt="' + m.group(1).replace('"', "&quot;") + '">'), text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\[[^\]]*\]", r"\1", text)
    text = re.sub(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1", r"<strong>\2</strong>", text, flags=re.S)
    text = re.sub(r"(?<![\w*])\*(?=\S)(.+?)(?<=\S)\*(?![\w*])", r"<em>\1</em>", text, flags=re.S)
    text = re.sub(r"(?<![\w_])_(?=\S)(.+?)(?<=\S)_(?![\w_])", r"<em>\1</em>", text, flags=re.S)
    text = re.sub(r"~~(?=\S)(.+?)(?<=\S)~~", r"<s>\1</s>", text, flags=re.S)
    text = re.sub(r"(?: {2,}|\\)\n", "<br>\n", text)
    return re.sub(r"\x00(\d+)\x00", lambda m: kept[int(m.group(1))], text)


def markdown_to_html(text: str) -> str:
    """The common part of Markdown as HTML: headings, paragraphs, emphasis,
    quotes, lists, rules, code.  Links keep their words, pictures their
    descriptions."""
    lines = text.split("\n")
    out: list[str] = []
    paragraph: list[str] = []

    def flush() -> None:
        if paragraph:
            out.append("<p>" + _md_inline("\n".join(paragraph)) + "</p>")
            paragraph.clear()

    i = 0
    while i < len(lines):
        line = lines[i]
        fence = _FENCE.match(line)
        if fence:
            flush()
            code: list[str] = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith(fence.group(1)[:3]):
                code.append(lines[i])
                i += 1
            i += 1
            out.append("<pre>" + escape("\n".join(code), quote=False) + "</pre>")
            continue
        if not line.strip():
            flush()
            i += 1
            continue
        heading = _ATX.match(line)
        if heading:
            flush()
            level = len(heading.group(1))
            out.append(f"<h{level}>{_md_inline(heading.group(2))}</h{level}>")
            i += 1
            continue
        if paragraph and _SETEXT.match(line):
            level = 1 if line.strip().startswith("=") else 2
            content = " ".join(paragraph)
            paragraph.clear()
            out.append(f"<h{level}>{_md_inline(content)}</h{level}>")
            i += 1
            continue
        if _RULE.match(line):
            flush()
            out.append("<hr>")
            i += 1
            continue
        if line.lstrip().startswith(">"):
            flush()
            quoted: list[str] = []
            while i < len(lines) and lines[i].lstrip().startswith(">"):
                quoted.append(re.sub(r"^\s*>\s?", "", lines[i]))
                i += 1
            out.append("<blockquote>" + markdown_to_html("\n".join(quoted)) + "</blockquote>")
            continue
        item = _ITEM.match(line)
        if item:
            flush()
            ordered = item.group(1)[0].isdigit()
            items: list[str] = []
            while i < len(lines):
                item = _ITEM.match(lines[i])
                if item:
                    items.append(item.group(2))
                elif lines[i].strip() and lines[i][:1] in (" ", "\t") and items:
                    items[-1] += " " + lines[i].strip()
                else:
                    break
                i += 1
            tag = "ol" if ordered else "ul"
            out.append(f"<{tag}>" + "".join(f"<li>{_md_inline(it)}</li>" for it in items) + f"</{tag}>")
            continue
        paragraph.append(line)
        i += 1
    flush()
    return "\n".join(out)


def read_markdown(text: str) -> Work:
    """A Markdown file as a book: its chapters begin at its headings."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    said: dict[str, str] = {}
    front = _FRONT.match(text)
    if front:                           # what the file says of itself, between "---" lines
        for line in front.group(1).split("\n"):
            key, colon, value = line.partition(":")
            if colon and value.strip():
                said[key.strip().lower()] = value.strip().strip("\"'")
        text = text[front.end():]
    work = html_book(markdown_to_html(text), source="markdown")
    if said.get("title"):
        work.title = said["title"]
    if said.get("author"):
        work.authors = [said["author"]]
    return work
