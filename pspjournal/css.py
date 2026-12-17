"""A deliberately small CSS engine for AO3 "work skins".

AO3 lets authors attach a stylesheet (a *work skin*) to a story.  That is how
fics get text-message bubbles, e-mails, chat logs, coloured speech and so on:
the HTML only says ``<span class="breply">`` and the skin says what that looks
like.  To carry those effects over to the PSP the converter needs to know what
each element's CSS actually resolves to, so this module implements just enough
of CSS to answer that:

* a tolerant parser (comments, ``@media``, nested blocks, ``!important``)
* selectors: type, ``.class``, ``#id``, ``[attr]``, descendant / child /
  sibling combinators, the structural pseudo-classes, ``::before``/``::after``
* the cascade (importance, specificity, source order)
* expansion of the shorthands the converter cares about
* value helpers: colours, lengths, ``content`` strings

It is not a general CSS implementation and does not try to be.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Optional

from bs4.element import Tag

__all__ = ["StyleSheet", "parse_color", "parse_length", "parse_content", "to_hex"]

# ---------------------------------------------------------------------------
# values
# ---------------------------------------------------------------------------

_NAMED_COLORS = {
    "aliceblue": "f0f8ff", "antiquewhite": "faebd7", "aqua": "00ffff", "aquamarine": "7fffd4",
    "azure": "f0ffff", "beige": "f5f5dc", "bisque": "ffe4c4", "black": "000000",
    "blanchedalmond": "ffebcd", "blue": "0000ff", "blueviolet": "8a2be2", "brown": "a52a2a",
    "burlywood": "deb887", "cadetblue": "5f9ea0", "chartreuse": "7fff00", "chocolate": "d2691e",
    "coral": "ff7f50", "cornflowerblue": "6495ed", "cornsilk": "fff8dc", "crimson": "dc143c",
    "cyan": "00ffff", "darkblue": "00008b", "darkcyan": "008b8b", "darkgoldenrod": "b8860b",
    "darkgray": "a9a9a9", "darkgreen": "006400", "darkgrey": "a9a9a9", "darkkhaki": "bdb76b",
    "darkmagenta": "8b008b", "darkolivegreen": "556b2f", "darkorange": "ff8c00",
    "darkorchid": "9932cc", "darkred": "8b0000", "darksalmon": "e9967a", "darkseagreen": "8fbc8f",
    "darkslateblue": "483d8b", "darkslategray": "2f4f4f", "darkslategrey": "2f4f4f",
    "darkturquoise": "00ced1", "darkviolet": "9400d3", "deeppink": "ff1493",
    "deepskyblue": "00bfff", "dimgray": "696969", "dimgrey": "696969", "dodgerblue": "1e90ff",
    "firebrick": "b22222", "floralwhite": "fffaf0", "forestgreen": "228b22", "fuchsia": "ff00ff",
    "gainsboro": "dcdcdc", "ghostwhite": "f8f8ff", "gold": "ffd700", "goldenrod": "daa520",
    "gray": "808080", "green": "008000", "greenyellow": "adff2f", "grey": "808080",
    "honeydew": "f0fff0", "hotpink": "ff69b4", "indianred": "cd5c5c", "indigo": "4b0082",
    "ivory": "fffff0", "khaki": "f0e68c", "lavender": "e6e6fa", "lavenderblush": "fff0f5",
    "lawngreen": "7cfc00", "lemonchiffon": "fffacd", "lightblue": "add8e6", "lightcoral": "f08080",
    "lightcyan": "e0ffff", "lightgoldenrodyellow": "fafad2", "lightgray": "d3d3d3",
    "lightgreen": "90ee90", "lightgrey": "d3d3d3", "lightpink": "ffb6c1", "lightsalmon": "ffa07a",
    "lightseagreen": "20b2aa", "lightskyblue": "87cefa", "lightslategray": "778899",
    "lightslategrey": "778899", "lightsteelblue": "b0c4de", "lightyellow": "ffffe0",
    "lime": "00ff00", "limegreen": "32cd32", "linen": "faf0e6", "magenta": "ff00ff",
    "maroon": "800000", "mediumaquamarine": "66cdaa", "mediumblue": "0000cd",
    "mediumorchid": "ba55d3", "mediumpurple": "9370db", "mediumseagreen": "3cb371",
    "mediumslateblue": "7b68ee", "mediumspringgreen": "00fa9a", "mediumturquoise": "48d1cc",
    "mediumvioletred": "c71585", "midnightblue": "191970", "mintcream": "f5fffa",
    "mistyrose": "ffe4e1", "moccasin": "ffe4b5", "navajowhite": "ffdead", "navy": "000080",
    "oldlace": "fdf5e6", "olive": "808000", "olivedrab": "6b8e23", "orange": "ffa500",
    "orangered": "ff4500", "orchid": "da70d6", "palegoldenrod": "eee8aa", "palegreen": "98fb98",
    "paleturquoise": "afeeee", "palevioletred": "db7093", "papayawhip": "ffefd5",
    "peachpuff": "ffdab9", "peru": "cd853f", "pink": "ffc0cb", "plum": "dda0dd",
    "powderblue": "b0e0e6", "purple": "800080", "rebeccapurple": "663399", "red": "ff0000",
    "rosybrown": "bc8f8f", "royalblue": "4169e1", "saddlebrown": "8b4513", "salmon": "fa8072",
    "sandybrown": "f4a460", "seagreen": "2e8b57", "seashell": "fff5ee", "sienna": "a0522d",
    "silver": "c0c0c0", "skyblue": "87ceeb", "slateblue": "6a5acd", "slategray": "708090",
    "slategrey": "708090", "snow": "fffafa", "springgreen": "00ff7f", "steelblue": "4682b4",
    "tan": "d2b48c", "teal": "008080", "thistle": "d8bfd8", "tomato": "ff6347",
    "turquoise": "40e0d0", "violet": "ee82ee", "wheat": "f5deb3", "white": "ffffff",
    "whitesmoke": "f5f5f5", "yellow": "ffff00", "yellowgreen": "9acd32",
}

RGBA = tuple[int, int, int, float]

_FUNC_COLOR = re.compile(r"^(rgba?|hsla?)\(\s*([^)]*)\)$", re.I)
_COLOR_TOKEN = re.compile(r"#[0-9a-f]{3,8}\b|(?:rgba?|hsla?)\([^)]*\)|[a-z]+", re.I)


def _clamp(v: float, lo: float = 0.0, hi: float = 255.0) -> float:
    return lo if v < lo else hi if v > hi else v


def _hsl_to_rgb(h: float, s: float, l: float) -> tuple[int, int, int]:
    h = (h % 360) / 360.0
    q = l * (1 + s) if l < 0.5 else l + s - l * s
    p = 2 * l - q

    def channel(t: float) -> int:
        t %= 1.0
        if t < 1 / 6:
            v = p + (q - p) * 6 * t
        elif t < 1 / 2:
            v = q
        elif t < 2 / 3:
            v = p + (q - p) * (2 / 3 - t) * 6
        else:
            v = p
        return round(_clamp(v * 255))

    return channel(h + 1 / 3), channel(h), channel(h - 1 / 3)


def parse_color(value: str) -> Optional[RGBA]:
    """Parse one CSS colour.  Returns ``(r, g, b, alpha)`` or ``None``."""
    v = value.strip().lower()
    if not v:
        return None
    if v == "transparent":
        return (0, 0, 0, 0.0)
    if v.startswith("#"):
        h = v[1:]
        if not re.fullmatch(r"[0-9a-f]+", h):
            return None
        if len(h) in (3, 4):
            h = "".join(c * 2 for c in h)
        if len(h) == 6:
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 1.0)
        if len(h) == 8:
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), int(h[6:8], 16) / 255)
        return None
    m = _FUNC_COLOR.match(v)
    if m:
        kind = m.group(1)
        parts = [p for p in re.split(r"[\s,/]+", m.group(2).strip()) if p]
        if len(parts) < 3:
            return None
        try:
            alpha = 1.0
            if len(parts) >= 4:
                a = parts[3]
                alpha = float(a[:-1]) / 100 if a.endswith("%") else float(a)
            if kind.startswith("rgb"):
                rgb = []
                for p in parts[:3]:
                    rgb.append(float(p[:-1]) * 2.55 if p.endswith("%") else float(p))
                r, g, b = (round(_clamp(c)) for c in rgb)
            else:
                hue = float(re.sub(r"deg$", "", parts[0]))
                r, g, b = _hsl_to_rgb(hue, _clamp(float(parts[1].rstrip("%")) / 100, 0, 1),
                                      _clamp(float(parts[2].rstrip("%")) / 100, 0, 1))
        except ValueError:
            return None
        return (r, g, b, _clamp(alpha, 0, 1))
    if v in _NAMED_COLORS:
        h = _NAMED_COLORS[v]
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 1.0)
    return None


def find_color(value: str) -> Optional[RGBA]:
    """Find the first colour inside a shorthand such as ``background``."""
    value = re.sub(r"url\([^)]*\)", " ", value)      # "url(red.png)" is not red
    for m in _COLOR_TOKEN.finditer(value):
        c = parse_color(m.group())
        if c is not None:
            return c
    return None


def to_hex(color: RGBA, backdrop: tuple[int, int, int] = (255, 255, 255)) -> str:
    """Flatten a colour onto ``backdrop`` and return ``RRGGBB``."""
    r, g, b, a = color
    if a < 1.0:
        r = round(r * a + backdrop[0] * (1 - a))
        g = round(g * a + backdrop[1] * (1 - a))
        b = round(b * a + backdrop[2] * (1 - a))
    return f"{r:02X}{g:02X}{b:02X}"


_LENGTH = re.compile(r"^(-?\d*\.?\d+)(px|em|rem|ex|ch|pt|pc|in|cm|mm|%|vw|vh)?$", re.I)
_UNIT_PX = {"px": 1.0, "pt": 96 / 72, "pc": 16.0, "in": 96.0, "cm": 96 / 2.54, "mm": 96 / 25.4}


def parse_length(value: str, em: float = 16.0, percent_of: float = 640.0) -> Optional[float]:
    """Convert a CSS length to (approximate) CSS pixels; ``None`` if not a length."""
    m = _LENGTH.match(value.strip())
    if not m:
        return None
    n = float(m.group(1))
    unit = (m.group(2) or "px").lower()
    if unit in _UNIT_PX:
        return n * _UNIT_PX[unit]
    if unit in ("em", "rem"):
        return n * em
    if unit in ("ex", "ch"):
        return n * em * 0.5
    return n / 100 * percent_of          # %, vw, vh


_CONTENT_PART = re.compile(r"""\s*(?:"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)'|attr\(\s*([\w-]+)\s*\)|([\w-]+(?:\([^)]*\))?))""")
_CSS_ESCAPE = re.compile(r"\\([0-9a-fA-F]{1,6})\s?|\\(.)", re.S)


def _unescape(s: str) -> str:
    def repl(m: re.Match[str]) -> str:
        if m.group(1):
            cp = int(m.group(1), 16)
            return "\n" if cp == 0x0A else chr(cp) if 0 < cp < 0x110000 else ""
        return "" if m.group(2) == "\n" else m.group(2)
    return _CSS_ESCAPE.sub(repl, s)


def parse_content(value: str, element: Optional[Tag] = None) -> str:
    """Evaluate a ``content:`` declaration to plain text (strings and attr())."""
    out: list[str] = []
    pos = 0
    value = value.strip()
    while pos < len(value):
        m = _CONTENT_PART.match(value, pos)
        if not m:
            break
        pos = m.end()
        if m.group(1) is not None:
            out.append(_unescape(m.group(1)))
        elif m.group(2) is not None:
            out.append(_unescape(m.group(2)))
        elif m.group(3) is not None and element is not None:
            attr = element.get(m.group(3))
            if isinstance(attr, list):
                attr = " ".join(attr)
            out.append(attr or "")
        # keywords (none, normal, open-quote, counter(), url()) produce nothing
    return "".join(out)


# ---------------------------------------------------------------------------
# selectors
# ---------------------------------------------------------------------------

_PSEUDO_ELEMENTS = {"before", "after"}
# Pseudo-classes that are simply true for static content.
_ALWAYS_TRUE = {"link", "any-link", "root-of-skin", "enabled", "read-only", "scope"}
_STRUCTURAL = {"first-child", "last-child", "only-child", "first-of-type", "last-of-type",
               "nth-child", "nth-last-child", "nth-of-type", "empty"}

_SIMPLE = re.compile(
    r"""
      (?P<tag>\*|[a-zA-Z][\w-]*)
    | \#(?P<id>[\w-]+)
    | \.(?P<cls>-?[_a-zA-Z][\w-]*)
    | \[\s*(?P<attr>[\w-]+)\s*(?:(?P<op>[~|^$*]?=)\s*(?P<val>"[^"]*"|'[^']*'|[^\]\s]+)\s*(?:[iIsS]\s*)?)?\]
    | (?P<colons>::?)(?P<pseudo>[\w-]+)(?:\((?P<arg>[^)]*)\))?
    """,
    re.X,
)


@dataclass
class _Compound:
    tag: Optional[str] = None
    ident: Optional[str] = None
    classes: tuple[str, ...] = ()
    attrs: tuple[tuple[str, Optional[str], Optional[str]], ...] = ()
    pseudos: tuple[tuple[str, Optional[str]], ...] = ()

    def is_empty(self) -> bool:
        return not (self.tag or self.ident or self.classes or self.attrs or self.pseudos)


def _siblings(el: Tag, same_type: bool = False) -> list[Tag]:
    parent = el.parent
    if parent is None:
        return [el]
    sibs = [c for c in parent.children if isinstance(c, Tag)]
    if same_type:
        sibs = [c for c in sibs if c.name == el.name]
    return sibs


def _nth_matches(arg: str, index: int) -> bool:
    """``index`` is 1-based.  Supports odd / even / N / An+B."""
    arg = arg.strip().lower().replace(" ", "")
    if arg == "odd":
        return index % 2 == 1
    if arg == "even":
        return index % 2 == 0
    m = re.fullmatch(r"([+-]?\d*)n([+-]\d+)?", arg)
    if m:
        a_txt = m.group(1)
        a = -1 if a_txt == "-" else 1 if a_txt in ("", "+") else int(a_txt)
        b = int(m.group(2) or 0)
        if a == 0:
            return index == b
        n, rem = divmod(index - b, a)
        return rem == 0 and n >= 0
    try:
        return index == int(arg)
    except ValueError:
        return False


def _compound_matches(c: _Compound, el: Tag) -> bool:
    if c.tag and c.tag != "*" and el.name != c.tag:
        return False
    if c.ident and el.get("id") != c.ident:
        return False
    if c.classes:
        have = el.get("class") or ()
        if isinstance(have, str):
            have = have.split()
        for cls in c.classes:
            if cls not in have:
                return False
    for name, op, val in c.attrs:
        actual = el.get(name)
        if actual is None:
            return False
        if isinstance(actual, list):
            actual = " ".join(actual)
        if op is None:
            continue
        if op == "=" and actual != val:
            return False
        if op == "~=" and val not in actual.split():
            return False
        if op == "|=" and not (actual == val or actual.startswith(val + "-")):
            return False
        if op == "^=" and not (val and actual.startswith(val)):
            return False
        if op == "$=" and not (val and actual.endswith(val)):
            return False
        if op == "*=" and not (val and val in actual):
            return False
    for name, arg in c.pseudos:
        if name in _ALWAYS_TRUE:
            continue
        if name == "first-child":
            if _siblings(el)[0] is not el:
                return False
        elif name == "last-child":
            if _siblings(el)[-1] is not el:
                return False
        elif name == "only-child":
            if len(_siblings(el)) != 1:
                return False
        elif name == "first-of-type":
            if _siblings(el, True)[0] is not el:
                return False
        elif name == "last-of-type":
            if _siblings(el, True)[-1] is not el:
                return False
        elif name in ("nth-child", "nth-last-child", "nth-of-type"):
            sibs = _siblings(el, name == "nth-of-type")
            idx = next(i for i, s in enumerate(sibs) if s is el) + 1
            if name == "nth-last-child":
                idx = len(sibs) - idx + 1
            if not _nth_matches(arg or "", idx):
                return False
        elif name == "empty":
            if any(True for _ in el.children):
                return False
        else:
            return False
    return True


@dataclass
class _Selector:
    # compounds[i] is reached from compounds[i-1] through combinators[i]
    compounds: list[_Compound]
    combinators: list[str]
    pseudo_element: Optional[str]
    specificity: tuple[int, int, int]

    def matches(self, el: Tag) -> bool:
        return self._match(len(self.compounds) - 1, el)

    def _match(self, i: int, el: Tag) -> bool:
        if not _compound_matches(self.compounds[i], el):
            return False
        if i == 0:
            return True
        comb = self.combinators[i]
        if comb == ">":
            parent = el.parent
            return isinstance(parent, Tag) and self._match(i - 1, parent)
        if comb == " ":
            parent = el.parent
            while isinstance(parent, Tag):
                if self._match(i - 1, parent):
                    return True
                parent = parent.parent
            return False
        prev = el.previous_sibling
        while prev is not None:
            if isinstance(prev, Tag):
                if self._match(i - 1, prev):
                    return True
                if comb == "+":
                    return False
            prev = prev.previous_sibling
        return False


def _split_top_level(text: str, sep: str) -> list[str]:
    """Split on ``sep`` outside of (), [] and quotes."""
    parts: list[str] = []
    depth = 0
    quote = ""
    start = 0
    i = 0
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\":
                i += 1
            elif ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
        elif ch in "([":
            depth += 1
        elif ch in ")]":
            depth = max(0, depth - 1)
        elif ch == sep and depth == 0:
            parts.append(text[start:i])
            start = i + 1
        i += 1
    parts.append(text[start:])
    return parts


def _parse_selector(text: str) -> Optional[_Selector]:
    text = text.strip()
    if not text:
        return None
    compounds: list[_Compound] = []
    combinators: list[str] = []
    pseudo_element: Optional[str] = None
    pending = ""            # combinator waiting for the next compound
    spec = [0, 0, 0]
    pos = 0
    cur: Optional[dict] = None

    def finish() -> bool:
        nonlocal cur, pending
        if cur is None:
            return True
        comp = _Compound(cur["tag"], cur["id"], tuple(cur["cls"]), tuple(cur["attrs"]),
                         tuple(cur["pseudos"]))
        cur = None
        # "#workskin" is the wrapper AO3 prefixes every rule with; our content
        # is always inside it, so it constrains nothing.
        if comp.ident == "workskin" and not (comp.tag or comp.classes or comp.attrs or comp.pseudos):
            if pending in ("+", "~"):
                return False
            pending = ""
            return True
        compounds.append(comp)
        combinators.append(pending or " ")
        pending = ""
        return True

    while pos < len(text):
        ch = text[pos]
        if ch.isspace():
            end = pos
            while end < len(text) and text[end].isspace():
                end += 1
            if not finish():
                return None
            if compounds and not pending:
                pending = " "
            pos = end
            continue
        if ch in ">+~":
            if not finish():
                return None
            pending = ch
            pos += 1
            continue
        m = _SIMPLE.match(text, pos)
        if not m:
            return None
        if pseudo_element:
            return None                     # nothing may follow ::before / ::after
        if cur is None:
            cur = {"tag": None, "id": None, "cls": [], "attrs": [], "pseudos": []}
        if m.group("tag"):
            cur["tag"] = m.group("tag").lower()
            if cur["tag"] != "*":
                spec[2] += 1
        elif m.group("id"):
            cur["id"] = m.group("id")
            spec[0] += 1
        elif m.group("cls"):
            cur["cls"].append(m.group("cls"))
            spec[1] += 1
        elif m.group("attr"):
            val = m.group("val")
            if val and val[0] in "\"'":
                val = val[1:-1]
            cur["attrs"].append((m.group("attr").lower(), m.group("op"), val))
            spec[1] += 1
        else:
            name = m.group("pseudo").lower()
            if name in _PSEUDO_ELEMENTS:
                pseudo_element = name
                spec[2] += 1
            elif m.group("colons") == "::":
                return None                 # ::first-letter, ::selection, ...
            elif name in _ALWAYS_TRUE or name in _STRUCTURAL:
                cur["pseudos"].append((name, m.group("arg")))
                spec[1] += 1
            else:
                return None                 # :hover, :focus, :not(), ... never match
        pos = m.end()

    if not finish() or pending in (">", "+", "~"):
        return None
    if not compounds:
        # A bare "#workskin" (or "#workskin::before") styles the wrapper only.
        return None
    combinators[0] = ""
    return _Selector(compounds, combinators, pseudo_element, (spec[0], spec[1], spec[2]))


# ---------------------------------------------------------------------------
# stylesheet
# ---------------------------------------------------------------------------

_COMMENT = re.compile(r"/\*.*?\*/", re.S)
_IMPORTANT = re.compile(r"\s*!\s*important\s*$", re.I)


@dataclass
class _Rule:
    selector: _Selector
    decls: dict[str, tuple[str, bool]]
    order: int


def _parse_declarations(body: str) -> dict[str, tuple[str, bool]]:
    decls: dict[str, tuple[str, bool]] = {}
    for part in _split_top_level(body, ";"):
        if ":" not in part:
            continue
        prop, _, value = part.partition(":")
        prop = prop.strip().lower()
        value = value.strip()
        if not prop or not value or not re.fullmatch(r"-?[a-z][a-z0-9-]*", prop):
            continue
        important = bool(_IMPORTANT.search(value))
        if important:
            value = _IMPORTANT.sub("", value).strip()
        for name, val in _expand(prop, value):
            old = decls.get(name)
            if old is None or important or not old[1]:
                decls[name] = (val, important)
    return decls


_BORDER_STYLES = {"solid", "dashed", "dotted", "double", "groove", "ridge", "inset", "outset"}
_FONT_SIZE_WORDS = {"xx-small", "x-small", "small", "medium", "large", "x-large", "xx-large",
                    "smaller", "larger"}


def _border_visible(value: str) -> bool:
    words = value.lower().split()
    if any(w in ("none", "hidden", "0", "0px") for w in words):
        return False
    return any(w in _BORDER_STYLES for w in words)


def _expand(prop: str, value: str) -> Iterable[tuple[str, str]]:
    """Reduce shorthands to the handful of longhands the converter reads."""
    low = value.lower()
    if prop in ("background", "background-color"):
        if prop == "background" and low in ("none", "initial", "unset"):
            yield "background-color", "transparent"
            return
        color = find_color(low)
        if color is not None:
            yield "background-color", low if prop == "background-color" else _rgba_text(color)
        return
    if prop in ("margin", "padding"):
        parts = _split_top_level(low, " ")
        parts = [p for p in parts if p]
        if not parts:
            return
        top = parts[0]
        right = parts[1] if len(parts) > 1 else top
        bottom = parts[2] if len(parts) > 2 else top
        left = parts[3] if len(parts) > 3 else right
        for side, val in (("top", top), ("right", right), ("bottom", bottom), ("left", left)):
            yield f"{prop}-{side}", val
        return
    if prop in ("border", "border-left", "border-right", "border-top", "border-bottom",
                "outline"):
        sides = ("left", "right", "top", "bottom") if prop in ("border", "outline") else (prop[7:],)
        visible = "1" if _border_visible(low) else "0"
        for side in sides:
            yield f"-border-{side}", visible
        return
    if prop == "border-style":
        visible = "1" if any(w in _BORDER_STYLES for w in low.split()) else "0"
        for side in ("left", "right", "top", "bottom"):
            yield f"-border-{side}", visible
        return
    if prop in ("border-width",) and low.strip() in ("0", "0px"):
        for side in ("left", "right", "top", "bottom"):
            yield f"-border-{side}", "0"
        return
    if prop in ("text-decoration", "text-decoration-line"):
        yield "text-decoration", low
        return
    if prop == "font":
        words = low.replace(",", " ").split()
        if "bold" in words or "bolder" in words or any(w in ("600", "700", "800", "900") for w in words):
            yield "font-weight", "bold"
        if "italic" in words or "oblique" in words:
            yield "font-style", "italic"
        if "small-caps" in words:
            yield "font-variant", "small-caps"
        for w in words:
            size = w.split("/")[0]
            if size in _FONT_SIZE_WORDS or (_LENGTH.match(size) and not size.isdigit()):
                yield "font-size", size
                break
        yield "font-family", low
        return
    if prop == "border-radius":
        yield "border-radius", low
        return
    yield prop, value if prop == "content" else low


def _rgba_text(c: RGBA) -> str:
    return f"rgba({c[0]},{c[1]},{c[2]},{c[3]:.3f})"


class StyleSheet:
    """Holds parsed rules and answers "what does this element look like?"."""

    def __init__(self, css_text: str = "") -> None:
        self.rules: list[_Rule] = []
        self._order = 0
        # Rules are bucketed by the right-most compound so that matching an
        # element only has to look at rules that could possibly apply to it.
        self._by_class: dict[str, list[_Rule]] = {}
        self._by_tag: dict[str, list[_Rule]] = {}
        self._by_id: dict[str, list[_Rule]] = {}
        self._universal: list[_Rule] = []
        if css_text:
            self.add(css_text)

    def __bool__(self) -> bool:
        return bool(self.rules)

    # -- parsing -----------------------------------------------------------

    def add(self, css_text: str) -> None:
        self._parse_block(_COMMENT.sub("", css_text))

    def _parse_block(self, text: str) -> None:
        pos = 0
        n = len(text)
        while pos < n:
            brace = text.find("{", pos)
            semi = text.find(";", pos)
            if brace == -1:
                break
            prelude = text[pos:brace].strip()
            if prelude.startswith("@") and semi != -1 and semi < brace:
                pos = semi + 1               # @import / @charset / @namespace
                continue
            end = self._matching_brace(text, brace)
            body = text[brace + 1:end]
            pos = end + 1
            if prelude.startswith("@"):
                at = prelude.split(None, 1)[0].lower()
                query = prelude[len(at):].lower()
                if at == "@media":
                    if "print" in query and "screen" not in query and "all" not in query:
                        continue
                    self._parse_block(body)
                elif at in ("@supports", "@layer", "@container"):
                    self._parse_block(body)
                continue                      # @font-face, @keyframes, @page ...
            decls = _parse_declarations(body)
            if not decls:
                continue
            for sel_text in _split_top_level(prelude, ","):
                sel = _parse_selector(sel_text)
                if sel is None:
                    continue
                self._order += 1
                self._index(_Rule(sel, decls, self._order))

    @staticmethod
    def _matching_brace(text: str, open_pos: int) -> int:
        depth = 0
        quote = ""
        i = open_pos
        while i < len(text):
            ch = text[i]
            if quote:
                if ch == "\\":
                    i += 1
                elif ch == quote:
                    quote = ""
            elif ch in "\"'":
                quote = ch
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return i
            i += 1
        return len(text)

    def _index(self, rule: _Rule) -> None:
        self.rules.append(rule)
        key = rule.selector.compounds[-1]
        if key.ident:
            self._by_id.setdefault(key.ident, []).append(rule)
        elif key.classes:
            self._by_class.setdefault(key.classes[0], []).append(rule)
        elif key.tag and key.tag != "*":
            self._by_tag.setdefault(key.tag, []).append(rule)
        else:
            self._universal.append(rule)

    # -- matching ----------------------------------------------------------

    def _candidates(self, el: Tag) -> list[_Rule]:
        out: list[_Rule] = list(self._universal)
        out += self._by_tag.get(el.name, ())
        classes = el.get("class") or ()
        if isinstance(classes, str):
            classes = classes.split()
        for cls in classes:
            out += self._by_class.get(cls, ())
        ident = el.get("id")
        if ident:
            out += self._by_id.get(ident, ())
        return out

    def _cascade(self, el: Tag, pseudo: Optional[str]) -> dict[str, str]:
        matched = [r for r in self._candidates(el)
                   if r.selector.pseudo_element == pseudo and r.selector.matches(el)]
        if not matched:
            return {}
        matched.sort(key=lambda r: (r.selector.specificity, r.order))
        result: dict[str, str] = {}
        important: set[str] = set()
        for rule in matched:
            for prop, (value, imp) in rule.decls.items():
                if prop in important and not imp:
                    continue
                result[prop] = value
                if imp:
                    important.add(prop)
        return result

    def style_for(self, el: Tag) -> dict[str, str]:
        """Declared (not inherited) properties for ``el`` after the cascade."""
        if not self.rules:
            return {}
        return self._cascade(el, None)

    def pseudo(self, el: Tag, which: str) -> tuple[str, dict[str, str]]:
        """Text and style generated by ``::before`` / ``::after`` (may be "")."""
        if not self.rules:
            return "", {}
        style = self._cascade(el, which)
        content = style.get("content")
        if not content or style.get("display") == "none":
            return "", style
        return parse_content(content, el), style
