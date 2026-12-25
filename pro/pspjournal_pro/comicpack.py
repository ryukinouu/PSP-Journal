# Part of PSP-Journal Pro. Copyright (C) 2026 Mahir Hassan. Licensed under GPL-3.0-or-later (see LICENSE).
"""Pictures made ready for the PSP: a comic folder of chapter files.

The PSP never opens a big picture and never scales one.  Here, on the
computer, every page is scaled with a good filter to the sizes the reader
shows, cut into pieces no larger than the PSP's screen, and written as
baseline JPEG, one file for each chapter (docs/FORMAT.md, "Comics"):

    vertical reading   the PSP held sideways: every page 272 wide, one under
                       the other, cut every 480 rows, and each piece turned
                       the way the screen lies then.  A webtoon's pictures
                       are one unbroken strip.
    full width         the PSP held as usual: every page 480 wide, one under
                       the other, cut every 272 rows.
    side by side       every page whole, 272 high: two next to each other.
                       Not for a webtoon.

    comics/<Title>/
        meta.txt     kind: comic, reading: down | rtl | ltr, ... and the chapter list
        about.txt    the "About" page
        c001.pjc     a chapter

Pages of a book are tidied first: a picture of two facing pages is cut into
the two, in reading order, and blank margins are trimmed (never more than a
tenth of the page from any side).
"""

from __future__ import annotations

import datetime as _dt
import io
import os
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from pspjournal import __version__
from pspjournal.bundle import read_meta
from pspjournal.library import COMIC_FOLDER
from pspjournal.pipeline import ComicResult
from pspjournal.textnorm import Normalizer, slugify

from .comic import READINGS, Comic, ComicChapter, ComicError, natural_key

__all__ = ["COMIC_FOLDER", "COMIC_FORMAT", "ComicOptions", "ComicResult", "PIECE_H", "PIECE_W",
           "decide_reading", "read_chapter_file", "self_test", "write_comic"]

COMIC_FORMAT = 2                # meta.txt "format:" of a comic (stories are 1)

PIECE_W, PIECE_H = 480, 272     # the PSP's screen: no picture in a chapter file is larger
MAGIC = b"PJC1"
HEADER = struct.Struct("<4sHHIIIIII")           # 32 bytes
PAGE = struct.Struct("<IIIIHHHH")               # 24 bytes
PIECE = struct.Struct("<II")                    # 8 bytes

FLAG_STRIP_ONLY = 1             # a webtoon: one strip, no pages to lay side by side
FLAG_RIGHT_TO_LEFT = 2
MARK_FIRST, MARK_SECOND, MARK_COVER = 1, 2, 4

PAGE_GAP = 6                    # rows between two pages at full width ...
VERTICAL_GAP = 4                # ... and in vertical reading, where a page is smaller
GAP_GREY = 16
WIDE = 1.2                      # a picture this much wider than high is two facing pages
TALL = 2.2                      # one this much higher than wide is a piece of a strip
MAX_STRIP = 0x7FFFFFF0          # (what the file's 32-bit numbers hold)


@dataclass
class ComicOptions:
    reading: str = ""           # one of READINGS, or "" to go by the file and the pictures
    quality: int = 82
    trim: bool = True


def _pillow():
    try:
        import PIL
        from PIL import Image, ImageChops, ImageOps
    except ImportError as exc:
        raise ComicError("Comics are converted with the Pillow package, which is not installed "
                         "(pip install -r requirements.txt).") from exc
    del PIL
    # a webtoon's strip is far larger than a photograph: let it be
    Image.MAX_IMAGE_PIXELS = 400_000_000
    return Image, ImageChops, ImageOps


# ---------------------------------------------------------------------------
# one picture
# ---------------------------------------------------------------------------

def _load(data: bytes, name: str):
    """The picture as an "L" (grey) or "RGB" image."""
    Image, _, ImageOps = _pillow()
    try:
        picture = Image.open(io.BytesIO(data))
        picture.load()
        picture = ImageOps.exif_transpose(picture)
    except Exception as exc:                                          # noqa: BLE001
        raise ComicError(f"{name} is not a picture that can be read ({str(exc) or type(exc).__name__}).") from exc
    if picture.mode in ("RGBA", "LA", "PA") or (picture.mode == "P" and "transparency" in picture.info):
        picture = picture.convert("RGBA")
        paper = Image.new("RGB", picture.size, (255, 255, 255))
        paper.paste(picture, mask=picture.getchannel("A"))
        picture = paper
    elif picture.mode in ("I", "I;16", "I;16B", "I;16L", "F"):
        low, high = picture.getextrema()
        scale = 255.0 / (high - low) if high > low else 1.0
        picture = picture.point(lambda v: (v - low) * scale).convert("L")
    elif picture.mode not in ("L", "RGB"):
        picture = picture.convert("L" if picture.mode == "1" else "RGB")
    if picture.mode == "RGB" and _is_grey(picture):
        picture = picture.convert("L")
    return picture


def _is_grey(picture) -> bool:
    """Is an RGB picture black, white and grey all over (most manga pages)?"""
    Image, ImageChops, _ = _pillow()
    small = picture.resize((64, 64), Image.BOX)
    r, g, b = small.split()
    return max(ImageChops.difference(r, g).getextrema()[1],
               ImageChops.difference(g, b).getextrema()[1]) < 12


def _trim(picture):
    """The page without its blank margins; at most a tenth is taken from a side."""
    Image, ImageChops, _ = _pillow()
    width, height = picture.size
    if width < 200 or height < 200:
        return picture
    grey = picture.convert("L")
    corners = [grey.getpixel(xy) for xy in ((2, 2), (width - 3, 2), (2, height - 3), (width - 3, height - 3))]
    paper = sorted(corners)[1]
    if max(corners) - min(corners) > 40:
        return picture                      # no plain margin to speak of
    ink = ImageChops.difference(grey, Image.new("L", grey.size, paper)).point(lambda v: 255 if v > 40 else 0)
    box = ink.getbbox()
    if box is None:
        return picture                      # a blank page stays a page
    left = min(box[0], width // 10)
    top = min(box[1], height // 10)
    right = max(box[2], width - width // 10)
    bottom = max(box[3], height - height // 10)
    if (left, top, right, bottom) == (0, 0, width, height):
        return picture
    return picture.crop((left, top, right, bottom))


def _encode(piece, quality: int) -> bytes:
    out = io.BytesIO()
    if piece.mode == "L":
        piece.save(out, "JPEG", quality=quality, optimize=True, progressive=False)
    else:
        piece.save(out, "JPEG", quality=quality, optimize=True, progressive=False, subsampling=2)
    return out.getvalue()


# ---------------------------------------------------------------------------
# how it is read
# ---------------------------------------------------------------------------

def _sizes(comic: Comic, most: int = 48) -> list[tuple[int, int]]:
    """(width, height) of a sample of the comic's pictures."""
    Image, _, _ = _pillow()
    pages = [page for chapter in comic.chapters for page in chapter.pages]
    step = max(1, len(pages) // most)
    sizes = []
    for page in pages[::step][:most]:
        try:
            with Image.open(io.BytesIO(page.read())) as picture:
                sizes.append(picture.size)
        except ComicError:
            raise
        except Exception:                                             # noqa: BLE001
            continue                        # (said when its turn comes to be converted)
    return sizes


def decide_reading(comic: Comic, asked: str = "") -> str:
    """How the comic is read: as asked; else as its ComicInfo.xml says; else
    by its pictures - mostly far taller than wide is a strip to read
    downwards, and pages are a manga's, right to left."""
    if asked in READINGS:
        return asked
    if comic.reading in READINGS:
        return comic.reading
    sizes = _sizes(comic)
    tall = sum(1 for width, height in sizes if height >= TALL * width)
    if sizes and tall * 2 >= len(sizes):
        return "down"
    return "rtl"


# ---------------------------------------------------------------------------
# a chapter
# ---------------------------------------------------------------------------

class _Strip:
    """Pages one under the other, ``width`` wide, cut into pieces of ``cut``
    rows as the strip grows.

    A ``turned`` strip is read with the PSP held sideways, its left end down.
    The top of each piece is then at the right-hand end of the screen, so the
    piece is written a quarter turn clockwise: the PSP copies it to the
    screen as it is.
    """

    def __init__(self, quality: int, width: int, cut: int, turned: bool = False) -> None:
        Image, _, _ = _pillow()
        self.quality = quality
        self.width = width
        self.cut = cut
        self.turned = turned
        self.piece = Image.new("RGB", (width, cut))
        self.used = 0
        self.colour = False
        self.height = 0
        self.jpegs: list[bytes] = []

    def add(self, picture) -> None:
        y = 0
        while y < picture.height:
            take = min(self.cut - self.used, picture.height - y)
            self.piece.paste(picture.crop((0, y, self.width, y + take)), (0, self.used))
            self.used += take
            y += take
            self.colour = self.colour or picture.mode != "L"
            if self.used == self.cut:
                self.flush()
        self.height += picture.height

    def gap(self, height: int) -> None:
        Image, _, _ = _pillow()
        self.add(Image.new("L", (self.width, height), GAP_GREY))

    def flush(self) -> None:
        Image, _, _ = _pillow()
        if not self.used:
            return
        piece = self.piece if self.used == self.cut else self.piece.crop((0, 0, self.width, self.used))
        if not self.colour:
            piece = piece.convert("L")
        if self.turned:
            piece = piece.transpose(Image.Transpose.ROTATE_270)
        self.jpegs.append(_encode(piece, self.quality))
        self.used = 0
        self.colour = False


def _pack_chapter(chapter: ComicChapter, reading: str, options: ComicOptions, landscape: bool,
                  step: Callable[[], None], warnings: list[str], shown: str) -> Optional[bytes]:
    """The chapter's file, or None when not one of its pictures could be read."""
    Image, _, ImageOps = _pillow()
    paged = reading != "down"
    vertical = _Strip(options.quality, PIECE_H, PIECE_W, turned=True)
    full = _Strip(options.quality, PIECE_W, PIECE_H)
    # for each page: y and height in vertical reading, y and height at full
    # width, its size as a whole page, marks
    table: list[tuple[int, int, int, int, int, int, int]] = []
    whole: list[bytes] = []

    for number, page in enumerate(chapter.pages, 1):
        try:
            picture = _load(page.read(), page.name)
        except ComicError as exc:
            warnings.append(f"{shown}: page {number} was left out ({exc})")
            step()
            continue
        parts = [(picture, 0)]
        if paged:
            if not landscape and picture.width >= WIDE * picture.height:
                # two facing pages in one picture: the one that is read first comes first
                half = picture.width // 2
                left = picture.crop((0, 0, half, picture.height))
                right = picture.crop((half, 0, picture.width, picture.height))
                first, second = (right, left) if reading == "rtl" else (left, right)
                parts = [(first, MARK_FIRST), (second, MARK_SECOND)]
            if options.trim:
                parts = [(_trim(part), marks) for part, marks in parts]
        for part, marks in parts:
            if part.width < 1 or part.height < 1:
                continue
            tall = max(1, round(part.height * PIECE_H / part.width))
            high = max(1, round(part.height * PIECE_W / part.width))
            if full.height + high + PAGE_GAP > MAX_STRIP:
                raise ComicError(f"{shown} is too long for one chapter.")
            if paged and table:
                vertical.gap(VERTICAL_GAP)
                full.gap(PAGE_GAP)
            spans = (vertical.height, tall, full.height, high)
            vertical.add(part.resize((PIECE_H, tall), Image.LANCZOS))
            full.add(part.resize((PIECE_W, high), Image.LANCZOS))
            if paged:
                fitted = ImageOps.contain(part, (PIECE_W, PIECE_H), Image.LANCZOS)
                whole.append(_encode(fitted, options.quality))
                if not table and number == 1:
                    marks |= MARK_COVER
                table.append((*spans, fitted.width, fitted.height, marks))
            else:
                table.append((*spans, 0, 0, 0))
        step()
    vertical.flush()
    full.flush()
    if not table:
        return None

    flags = (0 if paged else FLAG_STRIP_ONLY) | (FLAG_RIGHT_TO_LEFT if reading == "rtl" else 0)
    pieces = vertical.jpegs + full.jpegs + whole
    out = io.BytesIO()
    out.write(HEADER.pack(MAGIC, PIECE_W, PIECE_H, len(table), vertical.height, full.height,
                          len(whole), flags, 0))
    for row in table:
        out.write(PAGE.pack(*row, 0))
    at = HEADER.size + PAGE.size * len(table) + PIECE.size * len(pieces)
    for data in pieces:
        out.write(PIECE.pack(at, len(data)))
        at += len(data)
    for data in pieces:
        out.write(data)
    return out.getvalue()


def read_chapter_file(data: bytes) -> dict:
    """A chapter file taken apart again (the tests and the tools read it so).

    ``pages`` is, for each page, (y, height, whole width, whole height, marks)
    with its place at ``full`` width; ``upright`` is its (y, height) in
    ``vertical`` reading.  ``vertical``, ``full`` and ``whole`` are the JPEGs;
    ``vertical_height`` and ``full_height`` the two strips' heights."""
    if len(data) < HEADER.size:
        raise ValueError("too short")
    magic, width, height, pages, vertical_height, full_height, wholes, flags, _ = HEADER.unpack_from(data, 0)
    if magic != MAGIC or (width, height) != (PIECE_W, PIECE_H):
        raise ValueError("not a chapter file")
    verticals = -(-vertical_height // PIECE_W)
    fulls = -(-full_height // PIECE_H)
    at = HEADER.size
    rows = [PAGE.unpack_from(data, at + PAGE.size * i) for i in range(pages)]
    at += PAGE.size * pages
    spans = [PIECE.unpack_from(data, at + PIECE.size * i) for i in range(verticals + fulls + wholes)]
    if any(offset + length > len(data) for offset, length in spans):
        raise ValueError("a piece lies outside the file")
    jpegs = [data[offset:offset + length] for offset, length in spans]
    return {"pages": [row[2:7] for row in rows], "upright": [row[:2] for row in rows],
            "vertical": jpegs[:verticals], "full": jpegs[verticals:verticals + fulls],
            "whole": jpegs[verticals + fulls:],
            "vertical_height": vertical_height, "full_height": full_height, "flags": flags}


# ---------------------------------------------------------------------------
# the comic's folder
# ---------------------------------------------------------------------------

def _rows(folder: Path) -> list[tuple[str, int, str]]:
    """The chapter list of a comic that is already there: (file, pages, title)."""
    rows: list[tuple[str, int, str]] = []
    try:
        lines = (folder / "meta.txt").read_text(encoding="utf-8").split("\n")
    except (OSError, UnicodeDecodeError):
        return rows
    if "[chapters]" not in lines:
        return rows
    for line in lines[lines.index("[chapters]") + 1:]:
        parts = line.split("\t")
        if len(parts) >= 3 and re.fullmatch(r"c\d{3,6}\.pjc", parts[0]) and (folder / parts[0]).is_file():
            try:
                rows.append((parts[0], int(parts[1]), parts[2]))
            except ValueError:
                pass
    return rows


def _choose_folder(root: Path, title: str) -> tuple[Path, bool]:
    base = slugify(title, fallback="comic")
    number = 1
    while True:
        path = root / (base if number == 1 else f"{base}_{number}")
        if not path.exists():
            return path, False
        meta = read_meta(path)
        if meta.get("kind") == "comic" and meta.get("title") == title:
            return path, True
        number += 1


def _one_line(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _about(norm: Normalizer, title: str, author: str, reading: str, rows: list[tuple[str, int, str]],
           summary: str) -> str:
    how = {"down": "Downwards, as one strip", "rtl": "Pages, from right to left",
           "ltr": "Pages, from left to right"}[reading]
    def text(words: str) -> str:
        return norm.clean(_one_line(words)).replace("{", "{{")

    out = [f"{{h1}}{{center}}{text(title)}", ""]
    if author:
        out += [f"{{center}}by {text(author)}", ""]
    out += ["{hr}", "", "{h3}Details", "",
            f"{{b}}Read: {{/b}}{how}", "",
            f"{{b}}Chapters: {{/b}}{len(rows)}", "",
            f"{{b}}Pages: {{/b}}{sum(pages for _, pages, _ in rows):,}", ""]
    if summary.strip():
        out += ["{hr}", "", "{h3}Summary", ""]
        for paragraph in re.split(r"\n\s*\n", summary.strip()):
            out += [text(paragraph), ""]
    return "\n".join(out)


def _write(path: Path, data: bytes) -> None:
    """Whole or not at all: a cable pulled out leaves the old file, or none."""
    part = path.with_name(path.name + ".part")
    with open(part, "wb") as fh:
        fh.write(data)
        fh.flush()
        try:
            os.fsync(fh.fileno())
        except OSError:
            pass
    os.replace(part, path)


def write_comic(comic: Comic, comics_root: Path, options: Optional[ComicOptions] = None,
                on_progress: Optional[Callable[[int, int], None]] = None,
                on_status: Optional[Callable[[str], None]] = None) -> ComicResult:
    """Convert ``comic`` and write its folder into ``comics_root``.

    A comic that is already there under the same title is renewed.  When the
    title is a series' name (the file says so, or a folder was given), the
    chapters join the ones that are there: one of the same name is replaced,
    a new one is added.

    Raises :class:`pspjournal.comic.ComicError`, and ``OSError`` when the
    folder cannot be written.
    """
    options = options or ComicOptions()
    say = on_status or (lambda message: None)
    norm = Normalizer()
    title = _one_line(norm.clean(comic.title)) or "Comic"
    author = _one_line(norm.clean(", ".join(comic.authors)))
    reading = decide_reading(comic, options.reading)
    warnings: list[str] = []

    # a book whose pages are all wider than high is laid out that way: nothing in it is two pages
    landscape = False
    if reading != "down":
        sizes = _sizes(comic)
        landscape = bool(sizes) and sum(1 for w, h in sizes if w >= WIDE * h) * 2 > len(sizes)

    comics_root = Path(comics_root)
    comics_root.mkdir(parents=True, exist_ok=True)
    folder, exists = _choose_folder(comics_root, title)
    old = _rows(folder) if exists else []
    merge = exists and comic.series
    rows: list[tuple[str, int, str]] = list(old) if merge else []
    folder.mkdir(parents=True, exist_ok=True)

    total = max(comic.pages, 1)
    done = 0

    def step() -> None:
        nonlocal done
        done += 1
        if on_progress:
            on_progress(min(done, total), total)

    def free_name() -> str:
        # (a file that is no chapter of the comic any more may be written over)
        taken = {name for name, _, _ in rows}
        number = 1
        while f"c{number:03d}.pjc" in taken:
            number += 1
        return f"c{number:03d}.pjc"

    added = 0
    many = len(comic.chapters) > 1
    for index, chapter in enumerate(comic.chapters, 1):
        name = _one_line(norm.clean(chapter.title))
        shown = name or (f"Chapter {index}" if many else title)
        if many:
            say(f"Converting {shown} ({index} of {len(comic.chapters)})...")
        data = _pack_chapter(chapter, reading, options, landscape, step, warnings, shown)
        if data is None:
            warnings.append(f"{shown}: none of its pictures could be read, so it was left out")
            continue
        pages = HEADER.unpack_from(data, 0)[3]
        same = next((i for i, (_, _, old_title) in enumerate(rows) if name and old_title == name), None)
        if same is not None:
            file = rows[same][0]
            rows[same] = (file, pages, name)
        else:
            file = free_name()
            rows.append((file, pages, name))
        _write(folder / file, data)
        added += 1
    if not added:
        raise ComicError(f"None of the pictures in “{title}” could be read.")
    if merge:
        rows.sort(key=lambda row: natural_key(row[2]))

    # what is no longer part of the comic goes (never anything but chapter files)
    keep = {name for name, _, _ in rows}
    for leftover in list(folder.glob("c*.pjc")) + list(folder.glob("c*.pjc.part")):
        if leftover.name not in keep:
            try:
                leftover.unlink()
            except OSError:
                pass

    summary = comic.summary
    lines = [f"format: {COMIC_FORMAT}", "kind: comic", f"title: {title}",
             f"author: {author or 'Unknown'}", f"reading: {reading}",
             f"pages: {sum(pages for _, pages, _ in rows)}", f"chapters: {len(rows)}",
             f"source: {comic.source}", f"downloaded: {_dt.date.today().isoformat()}",
             f"generator: PSP-Journal {__version__}"]
    if summary.strip():
        lines.append(f"summary: {_one_line(norm.clean(summary))[:600]}")
    lines += ["", "[chapters]"]
    lines += [f"{file}\t{pages}\t{name}" for file, pages, name in rows]
    _write(folder / "about.txt", _about(norm, title, author, reading, rows, summary).encode("utf-8"))
    _write(folder / "meta.txt", ("\n".join(lines) + "\n").encode("utf-8"))

    size = sum(p.stat().st_size for p in folder.iterdir() if p.is_file())
    return ComicResult(path=folder, title=title, author=author or "Unknown", chapters=len(rows),
                       pages=sum(pages for _, pages, _ in rows), reading=reading, size=size,
                       added=added, updated_existing=exists, warnings=warnings)


def self_test() -> int:
    """Draw two pages, convert them, and read the chapter file back.

    This is how a packaged build is checked for what comics need: Pillow,
    with the parts of it that read PNG and write JPEG.
    """
    import tempfile
    import zipfile

    from .comic import open_comic

    try:
        Image, _, _ = _pillow()
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "Self Test.cbz"
            with zipfile.ZipFile(source, "w") as archive:
                for number, shade in enumerate((230, 90), 1):
                    page = io.BytesIO()
                    Image.new("L", (700, 1000), shade).save(page, "PNG")
                    archive.writestr(f"{number}.png", page.getvalue())
            comic = open_comic(source)
            try:
                result = write_comic(comic, Path(tmp) / COMIC_FOLDER, ComicOptions())
            finally:
                comic.close()
            parts = read_chapter_file((result.path / "c001.pjc").read_bytes())
            for data in parts["vertical"] + parts["full"] + parts["whole"]:
                Image.open(io.BytesIO(data)).load()
            pages = len(parts["pages"])
    except Exception as exc:                                          # noqa: BLE001
        print(f"self-test failed: a comic could not be converted ({exc!r})")
        return 1
    if pages != 2:
        print(f"self-test failed: a comic of 2 pages came out as {pages}")
        return 1
    print(f"self-test passed: a comic was converted ({pages} pages)")
    return 0
