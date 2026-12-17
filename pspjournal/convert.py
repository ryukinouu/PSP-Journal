"""HTML (+ work-skin CSS)  ->  the PSP reader's block markup.

The reader's chapter format is plain UTF-8 text (see docs/FORMAT.md):

* blocks (paragraphs) are separated by a blank line
* a newline inside a block is a forced line break
* a block may start with block tags:   {h2} {center} {quote} {bubble=R:1289FE:FFFFFF} ...
* inline tags toggle formatting:       {b}..{/b} {i}..{/i} {fg=CC0000}..{/fg} ...
* a literal ``{`` is written ``{{``

This module walks the HTML the way a browser would - working out for every
element whether it is block or inline, what it inherits, and what the work
skin says about it - and writes that down in the markup above.  The interesting
part is that authors' custom formatting survives: a floated ``<span>`` with a
background colour and rounded corners comes out as a chat bubble on the PSP.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Optional

from bs4.element import NavigableString, Tag

try:                                    # bs4 >= 4.10 gives <rt> text its own string class
    from bs4.element import RubyTextString
    _TEXT_TYPES: tuple[type, ...] = (NavigableString, RubyTextString)
except ImportError:                     # pragma: no cover
    _TEXT_TYPES = (NavigableString,)

from .css import StyleSheet, parse_color, parse_length, to_hex
from .textnorm import NBSP, Normalizer

__all__ = ["Block", "Converter", "render_blocks", "plain_text"]

# Text colour of AO3's default site skin.  Authors design work skins against
# it, so it is what un-coloured text inside a coloured box should use.
AO3_TEXT = "2A2A2A"

MAX_QUOTE = 3
MAX_INDENT = 4

_INLINE_TAGS = frozenset("""
    a abbr acronym b bdi bdo big br cite code data del dfn em font i img ins kbd label mark
    q rp rt ruby s samp small span strike strong sub sup time tt u var wbr
""".split())
_SKIP_TAGS = frozenset("""
    script style head title meta link noscript template select option button input textarea
    form colgroup col svg math canvas map area
""".split())
_MEDIA_TAGS = {"audio": "audio", "video": "video", "iframe": "embedded media",
               "embed": "embedded media", "object": "embedded media"}
_BLOCK_DISPLAYS = frozenset("""
    block flex grid table list-item flow-root table-row table-cell table-caption
    table-row-group table-header-group table-footer-group
""".split())

_WS = re.compile(r"[ \t\n\r\f]+")
_SUPERSCRIPT = str.maketrans("0123456789+-=()n", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿ")


# ---------------------------------------------------------------------------
# data model
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Inline:
    """Inherited character formatting."""
    bold: bool = False
    italic: bool = False
    underline: bool = False
    strike: bool = False
    mono: bool = False
    small: bool = False
    fg: Optional[str] = None        # RRGGBB
    bg: Optional[str] = None        # RRGGBB highlight
    transform: str = ""             # "", upper, lower, cap
    space: str = "normal"           # normal | pre | pre-line


@dataclass(frozen=True)
class BlockStyle:
    """Formatting that applies to a whole block."""
    heading: int = 0                # 0, or 1..3
    align: str = "l"                # l | c | r
    quote: int = 0                  # nesting depth of quote bars
    indent: int = 0                 # list / margin indentation steps
    bubble: Optional[tuple[str, str, str]] = None   # (side L|R|C|F, bg, fg)
    dim: bool = False               # secondary text colour (notes, summaries)


@dataclass
class Block:
    kind: str                       # "text" | "hr" | "gap"
    style: BlockStyle = field(default_factory=BlockStyle)
    lines: list[list[tuple[str, Inline]]] = field(default_factory=list)

    def text(self) -> str:
        return "\n".join("".join(t for t, _ in line) for line in self.lines)


# ---------------------------------------------------------------------------
# paragraph assembly
# ---------------------------------------------------------------------------

_BREAK = object()       # marker for a forced line break inside a paragraph


class _Paragraph:
    """Collects the inline content of the block currently being built."""

    def __init__(self) -> None:
        self.items: list = []           # (text, Inline) tuples and _BREAK markers
        self.prefix: Optional[str] = None   # list bullet waiting for the first text

    def add_text(self, text: str, inl: Inline) -> None:
        if not text:
            return
        if self.prefix is not None and text.strip(" \t\n\r\f"):
            self.items.append((self.prefix, replace(inl, bg=None, underline=False, strike=False)))
            self.prefix = None
        self.items.append((text, inl))

    def add_break(self) -> None:
        self.items.append(_BREAK)

    def is_blank(self) -> bool:
        return not self.items

    def take(self) -> list:
        items, self.items = self.items, []
        return items


def _collapse(items: list) -> list[list[tuple[str, Inline]]]:
    """Apply HTML white-space collapsing; returns the lines of one paragraph.

    Consecutive breaks are preserved as empty lines so the caller can decide
    what a double ``<br>`` means.
    """
    lines: list[list[tuple[str, Inline]]] = [[]]
    pending_space: Optional[Inline] = None    # a collapsed space not yet emitted

    def emit(text: str, inl: Inline) -> None:
        line = lines[-1]
        if line and line[-1][1] == inl:
            line[-1] = (line[-1][0] + text, inl)
        else:
            line.append((text, inl))

    for item in items:
        if item is _BREAK:
            pending_space = None
            lines.append([])
            continue
        text, inl = item
        if inl.space == "pre":
            for i, part in enumerate(text.split("\n")):
                if i:
                    lines.append([])
                if part:
                    # keep indentation and runs of spaces, but leave single
                    # interior spaces breakable so long lines can still wrap
                    part = re.sub(r"^ +| {2,}", lambda m: NBSP * len(m.group()), part)
                    emit(part, inl)
            pending_space = None
            continue
        if inl.space == "pre-line":
            chunks = text.split("\n")
        else:
            chunks = [text]
        for i, chunk in enumerate(chunks):
            if i:
                pending_space = None
                lines.append([])
            pos = 0
            for m in _WS.finditer(chunk):
                if m.start() > pos:
                    if pending_space is not None and lines[-1]:
                        emit(" ", pending_space)
                    pending_space = None
                    emit(chunk[pos:m.start()], inl)
                pending_space = inl
                pos = m.end()
            if pos < len(chunk):
                if pending_space is not None and lines[-1]:
                    emit(" ", pending_space)
                pending_space = None
                emit(chunk[pos:], inl)
    return lines


def _is_blank_line(line: list[tuple[str, Inline]]) -> bool:
    return not any(t.strip(" " + NBSP) for t, _ in line)


# ---------------------------------------------------------------------------
# the converter
# ---------------------------------------------------------------------------

class Converter:
    """Converts AO3 HTML fragments to :class:`Block` lists."""

    def __init__(self, stylesheet: Optional[StyleSheet] = None,
                 normalizer: Optional[Normalizer] = None, colours: bool = True) -> None:
        self.css = stylesheet or StyleSheet()
        self.norm = normalizer or Normalizer()
        # An AO3 work skin colours text to say something (who is speaking, a
        # phone screen).  A book's stylesheet says "black on white" for paper,
        # which would undo the reader's theme: there, colours are left out.
        self.colours = colours
        self._blocks: list[Block] = []
        self._para = _Paragraph()
        self._style_cache: dict[int, dict[str, str]] = {}
        self._force_inline = 0          # >0 while inside a table row

    # -- public ------------------------------------------------------------

    def convert(self, root: Optional[Tag], base: Optional[BlockStyle] = None) -> list[Block]:
        """Convert the children of ``root``; every block starts from ``base``."""
        if root is None:
            return []
        self._blocks = []
        self._para = _Paragraph()
        base = base or BlockStyle()
        self._children(root, Inline(), base)
        self._flush(base)
        return _tidy(self._blocks)

    # -- style helpers -----------------------------------------------------

    def _style(self, el: Tag) -> dict[str, str]:
        key = id(el)
        style = self._style_cache.get(key)
        if style is None:
            style = self._style_cache[key] = self.css.style_for(el)
        return style

    def _display(self, el: Tag, style: dict[str, str]) -> str:
        """Return "none", "block" or "inline" for an element."""
        name = el.name
        if name in _SKIP_TAGS:
            return "none"
        disp = style.get("display", "")
        if disp == "none" or style.get("visibility") in ("hidden", "collapse"):
            return "none"
        classes = el.get("class") or ()
        if "landmark" in classes:        # AO3's screen-reader-only headings
            return "none"
        # other ways skins hide text (usually labels meant for skin-less readers)
        if style.get("opacity") in ("0", "0.0", "0%") or style.get("font-size") in ("0", "0px", "0em", "0%"):
            return "none"
        color = style.get("color")
        if color:
            parsed = parse_color(color)
            if parsed is not None and parsed[3] < 0.08:
                return "none"
        if style.get("float") in ("left", "right") or style.get("position") in ("absolute", "fixed"):
            # Out-of-flow elements break the line they are in.
            return "block" if name not in ("img", "br") else "inline"
        if disp in _BLOCK_DISPLAYS:
            return "block"
        if disp.startswith("inline") or disp == "contents":
            return "inline"
        return "inline" if name in _INLINE_TAGS else "block"

    def _has_block_child(self, el: Tag) -> bool:
        for child in el.children:
            if not isinstance(child, Tag):
                continue
            d = self._display(child, self._style(child))
            if d == "block":
                return True
            if d == "inline" and self._has_block_child(child):
                return True
        return False

    def _color(self, value: Optional[str]) -> Optional[str]:
        if not self.colours or not value or value in ("inherit", "initial", "unset", "currentcolor"):
            return None
        c = parse_color(value)
        if c is None or c[3] < 0.08:
            return None
        return to_hex(c)

    def _inline(self, el: Tag, style: dict[str, str], inl: Inline) -> Inline:
        """Inherited formatting for the contents of ``el``."""
        name = el.name
        ch: dict = {}

        if name in ("b", "strong", "th", "dt", "summary"):     # headings use a bold face already
            ch["bold"] = True
        if name in ("i", "em", "cite", "dfn", "var", "address"):
            ch["italic"] = True
        if name in ("u", "ins"):
            ch["underline"] = True
        if name in ("s", "strike", "del"):
            ch["strike"] = True
        if name in ("code", "kbd", "samp", "tt", "pre"):
            ch["mono"] = True
        if name == "pre":
            ch["space"] = "pre"
        if name in ("small", "sub", "sup", "rt"):
            ch["small"] = True
        if name == "mark":
            ch["bg"], ch["fg"] = "FFF2A8", AO3_TEXT
        if name == "font":
            c = self._color(el.get("color"))
            if c:
                ch["fg"] = c

        weight = style.get("font-weight")
        if weight:
            if weight in ("bold", "bolder") or (weight.isdigit() and int(weight) >= 600):
                ch["bold"] = True
            elif weight in ("normal", "lighter") or weight.isdigit():
                ch["bold"] = False
        fstyle = style.get("font-style")
        if fstyle:
            ch["italic"] = fstyle in ("italic", "oblique") or fstyle.startswith("oblique")
        deco = style.get("text-decoration")
        if deco:
            if "none" in deco:
                ch["underline"] = ch["strike"] = False
            if "underline" in deco:
                ch["underline"] = True
            if "line-through" in deco:
                ch["strike"] = True
        family = style.get("font-family")
        if family:
            ch["mono"] = any(w in family for w in ("mono", "courier", "consolas", "menlo",
                                                   "typewriter", "fixed", "terminal"))
        size = style.get("font-size")
        if size:
            small = _is_small(size)
            if small is not None:
                ch["small"] = small
        transform = style.get("text-transform")
        if transform:
            ch["transform"] = {"uppercase": "upper", "lowercase": "lower",
                               "capitalize": "cap"}.get(transform, "")
        if style.get("font-variant", "").startswith("small-caps"):
            ch["transform"] = "upper"
            ch["small"] = True
        space = style.get("white-space")
        if space:
            ch["space"] = {"pre": "pre", "pre-wrap": "pre", "break-spaces": "pre",
                           "pre-line": "pre-line"}.get(space, "normal")

        fg = self._color(style.get("color"))
        if fg:
            ch["fg"] = fg
        return replace(inl, **ch) if ch else inl

    # -- tree walk ---------------------------------------------------------

    def _children(self, el: Tag, inl: Inline, blk: BlockStyle) -> None:
        for child in el.children:
            if isinstance(child, Tag):
                self._element(child, inl, blk)
            elif type(child) in _TEXT_TYPES:            # not comments, CDATA, doctypes...
                self._text(str(child), inl)

    def _text(self, text: str, inl: Inline) -> None:
        text = self.norm.clean(text)
        if inl.transform == "upper":
            text = text.upper()
        elif inl.transform == "lower":
            text = text.lower()
        elif inl.transform == "cap":
            text = re.sub(r"(?<![^\W_])[^\W\d_]", lambda m: m.group().upper(), text)
        self._para.add_text(text, inl)

    def _flush(self, blk: BlockStyle, own: bool = False) -> None:
        """Close the paragraph being built and turn it into blocks.

        ``own`` is true when the paragraph is the entire content of a block
        element (``<p><br></p>``) rather than loose content between blocks.
        """
        self._para.prefix = None
        if self._para.is_blank():
            return
        items = self._para.take()
        lines = _collapse(items)
        # Split at blank lines: "<br><br>" is how many authors separate
        # paragraphs, and a longer run of breaks is a deliberate gap.
        group: list[list[tuple[str, Inline]]] = []
        blanks = 0
        emitted = False
        for line in lines + [None]:                    # None = end sentinel
            if line is not None and not _is_blank_line(line):
                if blanks and group:
                    self._blocks.append(Block("text", blk, group))
                    emitted = True
                    group = []
                    if blanks >= 2:
                        self._blocks.append(Block("gap"))
                group.append(_strip_line(line))
                blanks = 0
            elif line is None:
                if group:
                    self._blocks.append(Block("text", blk, group))
                    emitted = True
            else:
                blanks += 1
        if not emitted:
            # Nothing visible.  A paragraph holding only &nbsp; or <br> is
            # deliberate spacing; plain white space between two tags is not,
            # and neither is the single <br> skins put between floated bubbles.
            breaks = sum(1 for item in items if item is _BREAK)
            if breaks >= (1 if own else 2) or any(t for line in lines for t, _ in line):
                self._blocks.append(Block("gap"))

    def _pseudo(self, el: Tag, which: str, inl: Inline) -> None:
        text, style = self.css.pseudo(el, which)
        if not text:
            return
        pin = self._inline(el, style, inl) if style else inl
        bg = self._color(style.get("background-color")) if style else None
        if bg:
            pin = replace(pin, bg=bg, fg=pin.fg or AO3_TEXT)
        for i, part in enumerate(text.split("\n")):
            if i:
                self._para.add_break()
            self._text(part, pin)
        if style.get("display") in _BLOCK_DISPLAYS:
            self._para.add_break()

    def _element(self, el: Tag, inl: Inline, blk: BlockStyle) -> None:
        name = el.name
        style = self._style(el)
        display = self._display(el, style)
        if display == "none":
            return

        # --- void / replaced elements -------------------------------------
        if name == "br":
            self._para.add_break()
            return
        if name == "wbr":
            return
        if name == "hr":
            self._flush(blk)
            self._blocks.append(Block("hr"))
            return
        if name == "img":
            alt = (el.get("alt") or el.get("title") or "").strip()
            label = f"[image: {alt}]" if alt else "[image]"
            self._text(label, replace(inl, italic=True))
            return
        if name in _MEDIA_TAGS:
            self._text(f"[{_MEDIA_TAGS[name]}]", replace(inl, italic=True))
            return
        if name == "rp":
            return

        inl2 = self._inline(el, style, inl)
        if self._force_inline and display == "block":
            display = "inline"
            self._text(" ", inl)

        # --- inline elements ----------------------------------------------
        if display == "inline":
            bg = self._color(style.get("background-color"))
            if bg:
                inl2 = replace(inl2, bg=bg, fg=inl2.fg or AO3_TEXT)
            self._pseudo(el, "before", inl2)
            if name == "q":
                self._text("“", inl2)
            elif name == "rt":
                self._text(" (", inl2)
            if name == "sup":
                self._superscript(el, inl, inl2, blk)
            else:
                self._children(el, inl2, blk)
            if name == "q":
                self._text("”", inl2)
            elif name == "rt":
                self._text(")", inl2)
            self._pseudo(el, "after", inl2)
            return

        # --- block elements -----------------------------------------------
        self._flush(blk)
        blk2 = self._block_style(el, style, blk, inl2)
        if blk2.bubble is not None:
            # Text inside a bubble takes the bubble's own colour by default.
            inl2 = replace(inl2, fg=None, bg=None)

        emitted_before = len(self._blocks)
        if name in ("ul", "ol", "menu"):
            self._list(el, inl2, blk2)
        elif name == "tr":
            self._row(el, inl2, blk2)
        else:
            if name == "li":                    # an <li> outside any list
                self._para.prefix = "• "
            self._pseudo(el, "before", inl2)
            self._children(el, inl2, blk2)
            self._pseudo(el, "after", inl2)
        self._flush(blk2, own=len(self._blocks) == emitted_before)

    def _superscript(self, el: Tag, inl: Inline, inl2: Inline, blk: BlockStyle) -> None:
        text = el.get_text().strip()
        if text and len(text) <= 4 and all(c in "0123456789+-=()n" for c in text):
            sup = text.translate(_SUPERSCRIPT)
            if all(self.norm.supported(c) for c in sup):
                self._text(sup, inl)
                return
        self._children(el, inl2, blk)

    def _block_style(self, el: Tag, style: dict[str, str], blk: BlockStyle,
                     inl: Inline) -> BlockStyle:
        name = el.name
        ch: dict = {}

        # alignment: CSS, the legacy align attribute, <center>
        align = style.get("text-align") or (el.get("align") or "").lower()
        if name == "center":
            align = "center"
        if align in ("center", "-webkit-center", "-moz-center"):
            ch["align"] = "c"
        elif align in ("right", "end"):
            ch["align"] = "r"
        elif align in ("left", "start", "justify"):
            ch["align"] = "l"

        if name in ("h1", "h2"):
            ch["heading"] = 2
        elif name in ("h3", "h4", "h5", "h6"):
            ch["heading"] = 3
        if name == "caption":
            ch["align"] = "c"

        # quote bars: real blockquotes, and boxes the author drew a border on
        bordered = style.get("-border-left") == "1"
        if name == "blockquote" or (bordered and self._has_block_child(el)):
            ch["quote"] = min(MAX_QUOTE, blk.quote + 1)

        # indentation from margins / padding
        steps = 0
        for prop in ("margin-left", "padding-left"):
            val = style.get(prop)
            if val and val != "auto":
                px = parse_length(val)
                if px and px > 0:
                    steps += px
        if name == "dd":
            steps += 32
        if steps >= 20:
            ch["indent"] = min(MAX_INDENT, blk.indent + max(1, round(steps / 32)))

        # coloured boxes
        bg = self._color(style.get("background-color"))
        leaf = not self._has_block_child(el)
        if bg and blk.bubble is None:
            fg = inl.fg or AO3_TEXT
            if leaf:
                # a box around one run of text: a chat bubble
                side = self._bubble_side(style, ch.get("align", blk.align))
                ch["bubble"] = (side, bg, fg)
                if side != "F":
                    ch["align"] = "l"
            elif not self._has_background_descendant(el):
                # a box around several paragraphs (a letter, a "system
                # message"): each paragraph becomes a full-width box and the
                # reader joins neighbours of the same colour into one.
                ch["bubble"] = ("F", bg, fg)
                ch.pop("quote", None)
            # otherwise it is a backdrop for bubbles of its own (a phone
            # screen); the bubbles carry the meaning, so the backdrop is dropped
        elif bordered and leaf and "quote" not in ch and blk.bubble is None:
            # a bordered one-liner (e.g. a note card) without a fill colour
            ch["quote"] = min(MAX_QUOTE, blk.quote + 1)
        return replace(blk, **ch) if ch else blk

    def _has_background_descendant(self, el: Tag) -> bool:
        for child in el.descendants:
            if isinstance(child, Tag) and self._color(self._style(child).get("background-color")):
                return True
        return False

    @staticmethod
    def _bubble_side(style: dict[str, str], align: str) -> str:
        flt = style.get("float")
        if flt == "right":
            return "R"
        if flt == "left":
            return "L"
        ml, mr = style.get("margin-left"), style.get("margin-right")
        if ml == "auto" and mr == "auto":
            return "C"
        if ml == "auto":
            return "R"
        if mr == "auto":
            return "L"
        if style.get("align-self") in ("flex-end", "end") or style.get("justify-self") == "end":
            return "R"
        if style.get("align-self") in ("flex-start", "start"):
            return "L"
        narrow = False
        for prop in ("max-width", "width"):
            val = style.get(prop)
            if val and val.endswith("%"):
                try:
                    narrow = narrow or float(val[:-1]) < 90
                except ValueError:
                    pass
        if style.get("display") in ("table", "inline-block") or narrow:
            return {"c": "C", "r": "R"}.get(align, "L")
        return "F"

    def _list(self, el: Tag, inl: Inline, blk: BlockStyle) -> None:
        ordered = el.name == "ol"
        try:
            number = int(el.get("start", 1))
        except (TypeError, ValueError):
            number = 1
        item_blk = replace(blk, indent=min(MAX_INDENT, blk.indent + 1))
        for child in el.children:
            if isinstance(child, Tag) and child.name == "li":
                style = self._style(child)
                if self._display(child, style) == "none":
                    continue
                marker = f"{number}. " if ordered else "• "
                if style.get("list-style-type") == "none" or style.get("list-style") == "none":
                    marker = ""
                number += 1
                self._flush(item_blk)
                self._para.prefix = marker or None
                li_inl = self._inline(child, style, inl)
                self._pseudo(child, "before", li_inl)
                self._children(child, li_inl, item_blk)
                self._pseudo(child, "after", li_inl)
                self._flush(item_blk)
            elif isinstance(child, Tag):
                self._element(child, inl, item_blk)
            elif type(child) in _TEXT_TYPES:
                self._text(str(child), inl)
        self._flush(item_blk)

    def _row(self, el: Tag, inl: Inline, blk: BlockStyle) -> None:
        """A table row becomes one paragraph: cells separated by a bar."""
        first = True
        self._force_inline += 1
        try:
            for cell in el.children:
                if not isinstance(cell, Tag) or cell.name not in ("td", "th"):
                    continue
                style = self._style(cell)
                if self._display(cell, style) == "none":
                    continue
                if not first:
                    # NBSP keeps the bar attached to the cell before it
                    self._para.add_text(f"{NBSP}| ", replace(inl, bold=False))
                first = False
                self._children(cell, self._inline(cell, style, inl), blk)
        finally:
            self._force_inline -= 1


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _is_small(size: str) -> Optional[bool]:
    """Is this ``font-size`` meaningfully smaller than body text?"""
    if size in ("smaller", "small", "x-small", "xx-small"):
        return True
    if size in ("medium", "large", "larger", "x-large", "xx-large"):
        return False
    if size.endswith("%"):
        try:
            return float(size[:-1]) < 86
        except ValueError:
            return None
    if size.endswith(("em", "rem")):
        try:
            return float(size.rstrip("rem")) < 0.86
        except ValueError:
            return None
    px = parse_length(size)
    if px is None:
        return None
    return px < 13.5


def _strip_line(line: list[tuple[str, Inline]]) -> list[tuple[str, Inline]]:
    """Trim ordinary spaces from both ends of a line (NBSP is kept)."""
    out = [(t, i) for t, i in line if t]
    while out and not out[0][0].strip(" "):
        out.pop(0)
    while out and not out[-1][0].strip(" "):
        out.pop()
    if out:
        out[0] = (out[0][0].lstrip(" "), out[0][1])
        out[-1] = (out[-1][0].rstrip(" "), out[-1][1])
    return out


def _tidy(blocks: list[Block]) -> list[Block]:
    """Drop redundant spacing: gaps at the edges, doubled, or next to rules."""
    out: list[Block] = []
    for b in blocks:
        if b.kind == "gap":
            if not out or out[-1].kind in ("gap", "hr"):
                continue
        elif b.kind == "hr":
            while out and out[-1].kind == "gap":
                out.pop()
            if out and out[-1].kind == "hr":
                continue
        out.append(b)
    while out and out[-1].kind == "gap":
        out.pop()
    return out


# ---------------------------------------------------------------------------
# serialisation
# ---------------------------------------------------------------------------

def _escape(text: str) -> str:
    return text.replace("{", "{{")


_FLAGS = (("bold", "b"), ("italic", "i"), ("underline", "u"), ("strike", "s"),
          ("mono", "m"), ("small", "sm"))


def _render_line(line: list[tuple[str, Inline]], state: Inline) -> tuple[str, Inline]:
    """Serialise one line, emitting only the tags needed to change state."""
    out: list[str] = []
    for text, inl in line:
        for attr, tag in _FLAGS:
            want, have = getattr(inl, attr), getattr(state, attr)
            if want != have:
                out.append("{%s}" % tag if want else "{/%s}" % tag)
        if inl.fg != state.fg:
            out.append("{fg=%s}" % inl.fg if inl.fg else "{/fg}")
        if inl.bg != state.bg:
            out.append("{bg=%s}" % inl.bg if inl.bg else "{/bg}")
        state = inl
        out.append(_escape(text))
    return "".join(out), state


def _block_tags(style: BlockStyle) -> str:
    tags: list[str] = []
    if style.heading:
        tags.append("{h%d}" % style.heading)
    if style.quote:
        tags.append("{quote}" if style.quote == 1 else "{quote=%d}" % style.quote)
    if style.indent:
        tags.append("{indent=%d}" % style.indent)
    if style.align == "c":
        tags.append("{center}")
    elif style.align == "r":
        tags.append("{right}")
    if style.bubble:
        tags.append("{bubble=%s:%s:%s}" % style.bubble)
    if style.dim:
        tags.append("{dim}")
    return "".join(tags)


def render_blocks(blocks: list[Block]) -> str:
    """Serialise blocks to chapter-file text (without a trailing newline)."""
    chunks: list[str] = []
    for block in blocks:
        if block.kind == "hr":
            chunks.append("{hr}")
            continue
        if block.kind == "gap":
            chunks.append("{gap}")
            continue
        state = Inline()
        rendered: list[str] = []
        for line in block.lines:
            text, state = _render_line(line, state)
            rendered.append(text)
        body = "\n".join(rendered)
        if not body.strip():
            continue
        chunks.append(_block_tags(block.style) + body)
    return "\n\n".join(chunks)


def plain_text(blocks: list[Block], sep: str = " ") -> str:
    """Unformatted text of a block list (used for meta.txt and word counts)."""
    return sep.join(b.text().replace("\n", " ") for b in blocks if b.kind == "text").strip()
