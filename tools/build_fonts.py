#!/usr/bin/env python3
"""Build the fonts that are embedded in the PSP reader.

The PSP has a 480x272 screen and (on a PSP-1000) very little RAM, so instead of
shipping full upstream font files we:

  1. download the upstream open-licensed fonts (mostly variable fonts),
  2. pin them to static instances (Regular / Bold / Italic / BoldItalic),
  3. subset them to the Unicode ranges a story can realistically contain,
  4. rename them (OFL "Reserved Font Name" etiquette for modified fonts),
  5. emit a coverage table so the desktop downloader knows *exactly* which
     characters the PSP can draw and can transliterate everything else.

Outputs
  psp_reader/assets/fonts/*.ttf|otf  embedded into EBOOT.PBP at link time
  psp_reader/assets/fonts/licenses/  upstream licence texts
  pspjournal/font_coverage.py            generated coverage table

The outputs are committed, so this script only needs to be re-run when the
font selection changes.  A font that comes out as it already is on disk is not
written again (only its timestamp would change).
Requires: fonttools  (pip install fonttools)

Usage:  python tools/build_fonts.py [--cache DIR]
"""

from __future__ import annotations

import argparse
import io
import sys
import urllib.request
import zipfile
from pathlib import Path
from typing import NamedTuple

from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "psp_reader" / "assets" / "fonts"
COVERAGE_PY = ROOT / "pspjournal" / "font_coverage.py"

GF = "https://raw.githubusercontent.com/google/fonts/main/ofl/"
# OpenDyslexic is not on Google Fonts: its own repository, at a fixed commit
OD = "https://raw.githubusercontent.com/antijingoist/opendyslexic/77bda89f3f2069c78d81d33de43b461c2de6c48e/"
SOURCES = {
    "Literata.ttf": GF + "literata/Literata%5Bopsz%2Cwght%5D.ttf",
    "Literata-Italic.ttf": GF + "literata/Literata-Italic%5Bopsz%2Cwght%5D.ttf",
    "Literata-OFL.txt": GF + "literata/OFL.txt",
    "AtkinsonNext.ttf": GF + "atkinsonhyperlegiblenext/AtkinsonHyperlegibleNext%5Bwght%5D.ttf",
    "AtkinsonNext-Italic.ttf": GF + "atkinsonhyperlegiblenext/AtkinsonHyperlegibleNext-Italic%5Bwght%5D.ttf",
    "AtkinsonNext-OFL.txt": GF + "atkinsonhyperlegiblenext/OFL.txt",
    "AtkinsonMono.ttf": GF + "atkinsonhyperlegiblemono/AtkinsonHyperlegibleMono%5Bwght%5D.ttf",
    "AtkinsonMono-OFL.txt": GF + "atkinsonhyperlegiblemono/OFL.txt",
    "CharisSIL-Regular.ttf": GF + "charissil/CharisSIL-Regular.ttf",
    "CharisSIL-Bold.ttf": GF + "charissil/CharisSIL-Bold.ttf",
    "CharisSIL-Italic.ttf": GF + "charissil/CharisSIL-Italic.ttf",
    "CharisSIL-BoldItalic.ttf": GF + "charissil/CharisSIL-BoldItalic.ttf",
    "CharisSIL-OFL.txt": GF + "charissil/OFL.txt",
    "Bitter.ttf": GF + "bitter/Bitter%5Bwght%5D.ttf",
    "Bitter-Italic.ttf": GF + "bitter/Bitter-Italic%5Bwght%5D.ttf",
    "Bitter-OFL.txt": GF + "bitter/OFL.txt",
    "Nunito.ttf": GF + "nunito/Nunito%5Bwght%5D.ttf",
    "Nunito-Italic.ttf": GF + "nunito/Nunito-Italic%5Bwght%5D.ttf",
    "Nunito-OFL.txt": GF + "nunito/OFL.txt",
    "OpenDyslexic-Regular.otf": OD + "compiled/OpenDyslexic-Regular.otf",
    "OpenDyslexic-Bold.otf": OD + "compiled/OpenDyslexic-Bold.otf",
    "OpenDyslexic-Italic.otf": OD + "compiled/OpenDyslexic-Italic.otf",
    "OpenDyslexic-BoldItalic.otf": OD + "compiled/OpenDyslexic-BoldItalic.otf",
    "OpenDyslexic-OFL.txt": OD + "OFL.txt",
    "NotoEmoji.ttf": GF + "notoemoji/NotoEmoji%5Bwght%5D.ttf",
    "NotoEmoji-OFL.txt": GF + "notoemoji/OFL.txt",
    "dejavu.zip": "https://github.com/dejavu-fonts/dejavu-fonts/releases/download/"
                  "version_2_37/dejavu-fonts-ttf-2.37.zip",
}

# --- Unicode ranges -------------------------------------------------------

def _r(a: int, b: int) -> set[int]:
    return set(range(a, b + 1))

TEXT = (
    _r(0x20, 0x7E) | _r(0xA0, 0xFF)        # ASCII, Latin-1
    | _r(0x100, 0x24F)                     # Latin Extended-A/B
    | _r(0x2B0, 0x2FF)                     # spacing modifier letters
    | _r(0x300, 0x36F)                     # combining diacritics
    | _r(0x370, 0x3FF)                     # Greek
    | _r(0x400, 0x4FF)                     # Cyrillic
    | _r(0x1E00, 0x1EFF)                   # Latin Extended Additional
    | _r(0x2010, 0x205E)                   # general punctuation
    | _r(0x2070, 0x209F)                   # super/subscripts
    | _r(0x20A0, 0x20BF)                   # currency
    | _r(0x2100, 0x218F)                   # letterlike, number forms
    | {0xFFFD}
)
SYMBOLS = (
    _r(0x2190, 0x21FF)                     # arrows
    | _r(0x2200, 0x22FF)                   # math operators
    | _r(0x2300, 0x23FF)                   # misc technical
    | _r(0x2460, 0x24FF)                   # enclosed alphanumerics
    | _r(0x2500, 0x259F)                   # box drawing, block elements
    | _r(0x25A0, 0x25FF)                   # geometric shapes
    | _r(0x2600, 0x27BF)                   # misc symbols, dingbats
    | _r(0x27C0, 0x27FF) | _r(0x2900, 0x297F)
    | _r(0x2B00, 0x2BFF)                   # misc symbols and arrows
    | _r(0x3000, 0x303F)                   # CJK punctuation
)
EMOJI = _r(0x1F000, 0x1FAFF) | _r(0x2600, 0x27BF) | _r(0x2B00, 0x2BFF) | _r(0x2300, 0x23FF)

# --- reading families -----------------------------------------------------

class Family(NamedTuple):
    name: str               # what the modified fonts are called
    prefix: str             # their files: <prefix>-Regular.ttf, ...
    # regular, bold, italic, bold italic: (upstream file, axis values or None, style)
    styles: list[tuple[str, dict[str, float] | None, str]]
    licence: str            # the upstream licence text, as fetched
    space: float | None = None      # a wider word space than the font's own, in ems


# In the order of the reader's FAMILY_* numbers (psp_reader/src/fonts.h).  The
# serif comes first: what it has in every style is what counts as text.
FAMILIES = [
    # Literata has an optical-size axis: a low value gives the sturdier, more
    # open letterforms that survive a 128 ppi LCD.
    Family("Reader Serif", "ReaderSerif", [
        ("Literata.ttf", {"opsz": 9, "wght": 420}, "Regular"),
        ("Literata.ttf", {"opsz": 9, "wght": 700}, "Bold"),
        ("Literata-Italic.ttf", {"opsz": 9, "wght": 420}, "Italic"),
        ("Literata-Italic.ttf", {"opsz": 9, "wght": 700}, "Bold Italic"),
    ], "Literata-OFL.txt"),
    Family("Reader Sans", "ReaderSans", [
        ("AtkinsonNext.ttf", {"wght": 400}, "Regular"),
        ("AtkinsonNext.ttf", {"wght": 700}, "Bold"),
        ("AtkinsonNext-Italic.ttf", {"wght": 400}, "Italic"),
        ("AtkinsonNext-Italic.ttf", {"wght": 700}, "Bold Italic"),
    ], "AtkinsonNext-OFL.txt"),
    # Charis SIL: Charter's design, drawn for low-resolution printers.  These are
    # the only reading fonts with full hinting, which keeps their stems and
    # x-height on whole pixels at small sizes.
    Family("Reader Classic", "ReaderClassic", [
        ("CharisSIL-Regular.ttf", None, "Regular"),
        ("CharisSIL-Bold.ttf", None, "Bold"),
        ("CharisSIL-Italic.ttf", None, "Italic"),
        ("CharisSIL-BoldItalic.ttf", None, "Bold Italic"),
    ], "CharisSIL-OFL.txt"),
    # Bitter: a slab serif made for reading on screens.  Its word space is a
    # fifth of an em, 3 pixels at the medium text size, which runs words
    # together; a quarter of an em gives them about the room Literata has.
    Family("Reader Slab", "ReaderSlab", [
        ("Bitter.ttf", {"wght": 400}, "Regular"),
        ("Bitter.ttf", {"wght": 700}, "Bold"),
        ("Bitter-Italic.ttf", {"wght": 400}, "Italic"),
        ("Bitter-Italic.ttf", {"wght": 700}, "Bold Italic"),
    ], "Bitter-OFL.txt", space=0.25),
    # Nunito: rounded.  A little above its regular weight, which is thin at 14 px.
    Family("Reader Rounded", "ReaderRounded", [
        ("Nunito.ttf", {"wght": 450}, "Regular"),
        ("Nunito.ttf", {"wght": 700}, "Bold"),
        ("Nunito-Italic.ttf", {"wght": 450}, "Italic"),
        ("Nunito-Italic.ttf", {"wght": 700}, "Bold Italic"),
    ], "Nunito-OFL.txt"),
    # OpenDyslexic: weighted bottoms and wide spacing, for readers with dyslexia.
    # Its outlines are CFF, so its files are .otf.
    Family("Reader Dyslexic", "ReaderDyslexic", [
        ("OpenDyslexic-Regular.otf", None, "Regular"),
        ("OpenDyslexic-Bold.otf", None, "Bold"),
        ("OpenDyslexic-Italic.otf", None, "Italic"),
        ("OpenDyslexic-BoldItalic.otf", None, "Bold Italic"),
    ], "OpenDyslexic-OFL.txt"),
]

# --- helpers --------------------------------------------------------------

def fetch(cache: Path) -> None:
    cache.mkdir(parents=True, exist_ok=True)
    for name, url in SOURCES.items():
        dest = cache / name
        if dest.exists() and dest.stat().st_size > 0:
            continue
        print(f"  downloading {name}")
        req = urllib.request.Request(url, headers={"User-Agent": "font-build-script/1.0"})
        with urllib.request.urlopen(req, timeout=120) as resp:
            dest.write_bytes(resp.read())


def rename(font: TTFont, family: str, style: str) -> None:
    """Give a modified font its own name (and keep the upstream copyright)."""
    full = f"{family} {style}"
    ps = f"{family.replace(' ', '')}-{style.replace(' ', '')}"
    ribbi = style in ("Regular", "Bold", "Italic", "Bold Italic")
    values = {
        1: family if ribbi else full,
        2: style if ribbi else "Regular",
        3: f"{ps};PSPJournal",
        4: full,
        6: ps,
        16: family,
        17: style,
    }
    name = font["name"]
    name.names = [n for n in name.names if n.nameID in (0, 7, 8, 9, 11, 12, 13, 14)]
    for name_id, value in values.items():
        name.setName(value, name_id, 3, 1, 0x409)
        name.setName(value, name_id, 1, 0, 0)
    if "CFF " in font:
        # CFF outlines carry their names a second time
        cff = font["CFF "].cff
        cff.fontNames = [ps]
        top = cff.topDictIndex[0]
        top.FullName = full
        top.FamilyName = family


def make(src: Path, axes: dict[str, float] | None, keep: set[int],
         family: str, style: str, out_name: str, fake_italic: bool = False,
         space: float | None = None) -> set[int]:
    font = TTFont(io.BytesIO(src.read_bytes()))
    if axes and "fvar" in font:
        font = instancer.instantiateVariableFont(font, axes, inplace=False)
    have = set(font.getBestCmap().keys())
    unicodes = sorted(have & keep)

    opts = subset.Options()
    opts.layout_features = []          # glyphs are drawn one by one: no GSUB/GPOS
    opts.name_IDs = ["*"]
    opts.notdef_outline = True
    opts.glyph_names = False
    opts.hinting = True
    opts.drop_tables += ["DSIG", "STAT", "MVAR", "HVAR", "avar", "meta"]
    sub = subset.Subsetter(opts)
    sub.populate(unicodes=unicodes)
    sub.subset(font)

    if space is not None:
        cmap = font.getBestCmap()
        for glyph in {cmap[cp] for cp in (0x20, 0xA0) if cp in cmap}:
            font["hmtx"][glyph] = (round(space * font["head"].unitsPerEm), font["hmtx"][glyph][1])

    rename(font, family, style)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / out_name
    buf = io.BytesIO()
    font.save(buf)
    data = buf.getvalue()
    if not (out.exists() and _sans_timestamp(out.read_bytes()) == _sans_timestamp(data)):
        out.write_bytes(data)
    BUILT.add(out_name)
    print(f"  {out_name:<30} {len(unicodes):>5} chars  {len(data) / 1024:7.1f} KB")
    return set(unicodes)


BUILT: set[str] = set()     # the files this run has made


def make_family(cache: Path, family: Family, keep: set[int]) -> list[set[int]]:
    """Build the four styles of a reading family; returns what each one covers."""
    covered = []
    for source, axes, style in family.styles:
        out_name = f"{family.prefix}-{style.replace(' ', '')}{Path(source).suffix}"
        covered.append(make(cache / source, axes, keep, family.name, style, out_name,
                            space=family.space))
    return covered


def _sans_timestamp(data: bytes) -> dict[str, bytes]:
    """A font's tables, but for the time it was saved at (and the checksum that covers it)."""
    font = TTFont(io.BytesIO(data))
    tables = {tag: font.getTableData(tag) for tag in font.keys() if tag != "GlyphOrder"}
    head = bytearray(tables["head"])
    head[8:12] = bytes(4)       # checkSumAdjustment
    head[28:36] = bytes(8)      # modified
    tables["head"] = bytes(head)
    return tables


def to_ranges(cps: set[int]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for cp in sorted(cps):
        if out and cp == out[-1][1] + 1:
            out[-1] = (out[-1][0], cp)
        else:
            out.append((cp, cp))
    return out


def write_coverage(text: set[int], symbols: set[int], emoji: set[int]) -> None:
    def block(name: str, cps: set[int]) -> str:
        rows = to_ranges(cps)
        lines = [f"{name} = ("]
        for i in range(0, len(rows), 6):
            lines.append("    " + " ".join(f"(0x{a:X}, 0x{b:X})," for a, b in rows[i:i + 6]))
        lines.append(")")
        return "\n".join(lines)

    body = (
        '"""Characters the PSP reader can draw.  GENERATED by tools/build_fonts.py."""\n\n'
        "# Every (first, last) pair is an inclusive code point range.\n"
        "# TEXT    - present in *all four* styles of the serif and sans reading fonts\n"
        "# SYMBOLS - provided by the symbol fallback font\n"
        "# EMOJI   - provided by the monochrome emoji fallback font\n\n"
        + block("TEXT", text) + "\n\n" + block("SYMBOLS", symbols) + "\n\n"
        + block("EMOJI", emoji) + "\n\n"
        "_ALL = TEXT + SYMBOLS + EMOJI\n\n\n"
        "def build_set() -> frozenset[int]:\n"
        '    """Return every drawable code point as a set."""\n'
        "    return frozenset(cp for a, b in _ALL for cp in range(a, b + 1))\n"
    )
    COVERAGE_PY.parent.mkdir(parents=True, exist_ok=True)
    COVERAGE_PY.write_text(body, encoding="utf-8", newline="\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cache", type=Path, default=ROOT / "tools" / ".font_cache",
                    help="directory for downloaded upstream fonts")
    args = ap.parse_args()
    cache: Path = args.cache

    print("Fetching upstream fonts")
    fetch(cache)
    with zipfile.ZipFile(cache / "dejavu.zip") as z:
        for member in z.namelist():
            if member.endswith(("ttf/DejaVuSans.ttf", "LICENSE")):
                (cache / Path(member).name.replace("LICENSE", "DejaVu-LICENSE.txt")
                 ).write_bytes(z.read(member))

    print("Building reading fonts")
    serif, *others = FAMILIES
    # A character counts as "text" only if the serif family has it in every
    # style.  The other families are cut to that: whatever of it one lacks, the
    # reader takes from the serif face (or the symbols font, as for the serif).
    text = set.intersection(*make_family(cache, serif, TEXT))
    print(f"  serif text coverage: {len(text)} chars")
    for family in others:
        common = set.intersection(*make_family(cache, family, text))
        print(f"  {family.name.lower()} covers {len(common)} of them in every style")
    make(cache / "AtkinsonMono.ttf", {"wght": 400}, TEXT,
         "Reader Mono", "Regular", "ReaderMono-Regular.ttf")

    print("Building fallback fonts")
    # DejaVu Sans supplies glyphs the reading fonts lack: first any *letters*
    # missing from the serif face, then arrows, shapes, dingbats and so on.
    symbols = make(cache / "DejaVuSans.ttf", None, (TEXT | SYMBOLS) - text,
                   "Reader Symbols", "Regular", "ReaderSymbols-Regular.ttf")
    emoji = make(cache / "NotoEmoji.ttf", {"wght": 400}, EMOJI - text - symbols,
                 "Reader Emoji", "Regular", "ReaderEmoji-Regular.ttf")

    # fonts of an earlier selection that this one no longer has
    for stale in [*OUT_DIR.glob("*.ttf"), *OUT_DIR.glob("*.otf")]:
        if stale.name not in BUILT:
            print(f"  removing {stale.name}")
            stale.unlink()

    lic = OUT_DIR / "licenses"
    lic.mkdir(exist_ok=True)
    for name in (*(family.licence for family in FAMILIES), "AtkinsonMono-OFL.txt",
                 "NotoEmoji-OFL.txt", "DejaVu-LICENSE.txt"):
        (lic / name).write_bytes((cache / name).read_bytes())

    write_coverage(text, symbols, emoji)
    total = sum((OUT_DIR / name).stat().st_size for name in BUILT)
    print(f"Done: {total / 1024:.0f} KB of fonts, coverage table -> {COVERAGE_PY.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
