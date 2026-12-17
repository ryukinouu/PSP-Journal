"""Unicode clean-up for the PSP.

The PSP reader draws text with a fixed set of embedded fonts.  Anything those
fonts cannot draw would show up as a blank box, so every character leaving the
downloader is checked against the generated coverage table
(:mod:`pspjournal.font_coverage`) and, when it is not drawable, replaced by the
closest thing that is:

    1. canonical clean-up   exotic spaces, invisible controls, dash and quote
                            look-alikes are folded to one standard form
    2. direct hit           the fonts have the character: keep it (UTF-8)
    3. compatibility form   NFKC  (fullwidth forms, ligatures, "fancy" maths
                            alphabets used for fake bold/italic, ...)
    4. base letter          NFKD with the accents removed
    5. description          symbols and emoji become "[name]"
    6. give up              "?" (counted, so the GUI can warn about stories
                            written in a script the fonts do not cover)

With ``ascii_punctuation=True`` curly quotes, dashes and ellipses are further
flattened to plain ASCII.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter

from .font_coverage import build_set

NBSP = " "

_COVERED: frozenset[int] = build_set()


def _table(pairs: dict[str, str]) -> dict[int, str]:
    out: dict[int, str] = {}
    for chars, repl in pairs.items():
        for ch in chars:
            out[ord(ch)] = repl
    return out


# Characters that are removed outright: soft hyphen, zero-width characters,
# bidi controls, variation selectors, emoji skin tones, keycap combiner, tags.
_INVISIBLE = (
    [0x00AD, 0x034F, 0x061C, 0x180E, 0x20E3, 0xFEFF, 0xFFFC]
    + list(range(0x200B, 0x2010))
    + list(range(0x202A, 0x202F))
    + list(range(0x2060, 0x2070))
    + list(range(0xFE00, 0xFE10))
    + list(range(0x1F3FB, 0x1F400))
    + list(range(0xE0000, 0xE0080))
    + list(range(0xE0100, 0xE01F0))
)

_CANONICAL: dict[int, str] = {
    **{cp: "" for cp in _INVISIBLE},
    **_table({
        # every flavour of space becomes a normal (breaking) space...
        "            　": " ",
        # ...except the non-breaking ones, which stay non-breaking
        "  ": NBSP,
        "  \u0085\u000b\u000c": "\n",
        "\t": " ",
        # hyphen look-alikes
        "‐‑‒⁃﹣－": "-",
        "―⸺⸻": "—",          # horizontal bars -> em dash
        # quote look-alikes -> the standard curly quotes
        "‛": "‘", "‟": "“",
        "′ʹʼˈ": "'", "″ʺ〃": '"',
        "‵": "`", "‶": '"',
        "⁄∕": "/", "∖": "\\", "∗": "*", "∼〜～": "~",
        "․": ".", "‥": "..", "⋯": "…",
        "、": ", ", "。": ". ",
    }),
}
# C0/C1 control characters (keep newline, which the converter handles).
for _cp in list(range(0x00, 0x20)) + list(range(0x7F, 0xA0)):
    if _cp not in (0x0A, 0x09, 0x0B, 0x0C, 0x85):
        _CANONICAL[_cp] = ""
_CANONICAL[0x0D] = ""

_ASCII_PUNCT: dict[int, str] = _table({
    "‘’‚‹›": "'",
    "“”„«»": '"',
    "–−": "-",
    "—": "--",
    "…": "...",
    "•·‧": "*",
    NBSP: " ",
})

# Emoji that read better as an emoticon than as "[long official name]" if the
# emoji font ever lacks them.
_EMOTICONS: dict[int, str] = {
    0x2764: "<3", 0x1F494: "</3", 0x1F642: ":)", 0x1F600: ":D", 0x1F603: ":D",
    0x1F604: ":D", 0x1F60A: ":)", 0x1F609: ";)", 0x1F622: ":'(", 0x1F62D: ":'(",
    0x1F641: ":(", 0x2639: ":(", 0x1F61B: ":P", 0x1F61C: ";P", 0x1F602: "xD",
    0x1F923: "xD", 0x1F610: ":|", 0x1F62E: ":O", 0x1F618: ":*",
}

_REGIONAL_A = 0x1F1E6

_MARKS = ("Mn", "Me")
_MAX_MARKS_PER_LETTER = 2     # tames "zalgo" text


def _class_from_set(cps: frozenset[int]) -> str:
    """Build a regex character class body from a set of code points."""
    parts: list[str] = []
    start = prev = None
    for cp in sorted(cps):
        if prev is not None and cp == prev + 1:
            prev = cp
            continue
        if start is not None:
            parts.append(_span(start, prev))
        start = prev = cp
    if start is not None:
        parts.append(_span(start, prev))
    return "".join(parts)


def _span(a: int, b: int) -> str:
    esc = lambda cp: "\\U%08X" % cp  # noqa: E731
    return esc(a) if a == b else f"{esc(a)}-{esc(b)}"


# One or more characters that need individual attention: anything outside the
# coverage table, plus combining marks (so runs of them can be capped).
_NEEDS_WORK = re.compile("[^" + _class_from_set(_COVERED - {0x0A}) + "\n]+|[̀-ͯ]{3,}")
_FLAG = re.compile("[\U0001F1E6-\U0001F1FF]{2}")


class Normalizer:
    """Stateful text cleaner; keeps statistics about what it had to replace."""

    def __init__(self, ascii_punctuation: bool = False) -> None:
        self.ascii_punctuation = ascii_punctuation
        table = dict(_CANONICAL)
        if ascii_punctuation:
            table.update(_ASCII_PUNCT)
        self._table = table
        self._cache: dict[str, str] = {}
        self.total_chars = 0
        self.unsupported: Counter[str] = Counter()   # chars that became "?"
        self.described: Counter[str] = Counter()     # chars that became "[name]"

    # -- public ------------------------------------------------------------

    def clean(self, text: str) -> str:
        """Return ``text`` using only characters the PSP reader can draw."""
        if not text:
            return text
        text = unicodedata.normalize("NFC", text)
        text = _FLAG.sub(self._flag, text)
        text = text.translate(self._table)
        self.total_chars += len(text)
        if text.isascii():
            return text
        return _NEEDS_WORK.sub(self._fix_run, text)

    @property
    def unsupported_ratio(self) -> float:
        """Fraction of the processed text that could not be represented."""
        if not self.total_chars:
            return 0.0
        return sum(self.unsupported.values()) / self.total_chars

    def supported(self, ch: str) -> bool:
        return ord(ch) in _COVERED

    # -- internals ---------------------------------------------------------

    @staticmethod
    def _flag(m: re.Match[str]) -> str:
        a, b = (chr(ord(c) - _REGIONAL_A + ord("A")) for c in m.group())
        return f"[{a}{b}]"

    def _fix_run(self, m: re.Match[str]) -> str:
        out: list[str] = []
        marks = 0
        for ch in m.group():
            if unicodedata.category(ch) in _MARKS:
                marks += 1
                if marks > _MAX_MARKS_PER_LETTER:
                    continue
            else:
                marks = 0
            out.append(self._fix_char(ch))
        return "".join(out)

    def _fix_char(self, ch: str) -> str:
        cached = self._cache.get(ch)
        if cached is None:
            cached = self._cache[ch] = self._resolve(ch)
        if cached == "?":
            self.unsupported[ch] += 1
        elif cached.startswith("[") and len(cached) > 2 and ch != "[":
            self.described[ch] += 1
        return cached

    def _ok(self, s: str) -> bool:
        return bool(s) and all(ord(c) in _COVERED for c in s)

    def _resolve(self, ch: str) -> str:
        cp = ord(ch)
        if cp in _COVERED:
            return ch

        # compatibility decomposition: fullwidth forms, ligatures, maths letters
        compat = unicodedata.normalize("NFKC", ch).translate(self._table)
        if compat != ch and self._ok(compat):
            return compat

        # strip accents the fonts do not have
        base = "".join(c for c in unicodedata.normalize("NFKD", ch)
                       if unicodedata.category(c) not in _MARKS).translate(self._table)
        if base != ch and self._ok(base):
            return base

        cat = unicodedata.category(ch)
        if cat in _MARKS or cat[0] == "C":          # stray accents, controls, private use
            return ""
        if cat == "Zs":
            return " "
        if cp in _EMOTICONS:
            return _EMOTICONS[cp]
        if cat[0] == "S" or cat in ("Po", "No"):    # symbols, emoji, odd punctuation
            name = unicodedata.name(ch, "")
            if name:
                return "[" + name.lower() + "]"
        return "?"


def slugify(text: str, fallback: str = "story", max_len: int = 48) -> str:
    """Make a short, memory-stick-safe ASCII folder name from a title.

    PSP firmware is happiest with plain ASCII names, and FAT forbids a set of
    punctuation, so everything outside ``[A-Za-z0-9_-]`` is dropped.
    """
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_")
    if len(text) > max_len:
        text = text[:max_len].rstrip("_")
    return text or fallback
