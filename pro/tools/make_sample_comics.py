#!/usr/bin/env python3
# Part of PSP-Journal Pro. Copyright (C) 2026 Mahir Hassan. Licensed under GPL-3.0-or-later (see LICENSE).
"""Developer helper: rebuild the comics that the reader's tests read.

The folders pro/psp_reader/tests/sample_comic/ (pages, read from right to left)
and pro/psp_reader/tests/sample_webtoon/ (one strip, read downwards) are what
the downloader makes of a few drawn pictures, so the reader is tested
against the downloader's real output.  Run this after changing the chapter
file (pspjournal/comicpack.py, docs/FORMAT.md):

    python pro/tools/make_sample_comics.py

Every page has a shade of its own, flat a quarter of the way in from either
side: the scripted run (pro/psp_reader/tests/autotest_comics.txt) tells from the
brightness there which page is where on the screen.  What is drawn is kept to
the middle of the page and to its edges.
"""

from __future__ import annotations

import io
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "pro")]

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from pspjournal_pro.comic import open_comic  # noqa: E402
from pspjournal_pro.comicpack import ComicOptions, write_comic  # noqa: E402

TESTS = ROOT / "pro" / "psp_reader" / "tests"
DATE = "2026-12-15"
AUTHOR = "PSP-Journal sample"

PAGE = (700, 1000)
INK, PAPER = 24, 250


def _font(size: int):
    return ImageFont.load_default(size=size)


def _page(draw: ImageDraw.ImageDraw, left: int, number: int) -> None:
    """What is drawn on a page whose left edge is at ``left``: a frame at its
    edges, and down its middle a number, a speech bubble and a mark."""
    width, height = PAGE
    middle = left + width // 2
    draw.rectangle((left + 20, 20, left + width - 21, height - 21), outline=INK, width=5)
    draw.ellipse((middle - 46, 70, middle + 46, 162), fill=PAPER, outline=INK, width=5)
    draw.text((middle, 116), str(number), fill=INK, font=_font(64), anchor="mm")
    draw.rounded_rectangle((middle - 52, 440, middle + 52, 560), radius=40, fill=PAPER, outline=INK, width=5)
    for dx in (-24, 0, 24):
        draw.ellipse((middle + dx - 7, 493, middle + dx + 7, 507), fill=INK)
    draw.polygon(((middle, 850), (middle + 26, 880), (middle, 910), (middle - 26, 880)), fill=INK)


def page(number: int, shade: int) -> bytes:
    image = Image.new("L", PAGE, shade)
    _page(ImageDraw.Draw(image), 0, number)
    return _png(image)


def two_pages(left: tuple[int, int], right: tuple[int, int]) -> bytes:
    """One picture of two facing pages, each (number, shade), with a banner
    across the fold."""
    width, height = PAGE
    image = Image.new("L", (2 * width, height), left[1])
    draw = ImageDraw.Draw(image)
    draw.rectangle((width, 0, 2 * width, height), fill=right[1])
    _page(draw, 0, left[0])
    _page(draw, width, right[0])
    draw.rounded_rectangle((width - 130, 690, width + 130, 760), radius=30, fill=PAPER, outline=INK, width=5)
    return _png(image)


def strip(colour: tuple[int, int, int], number: int) -> bytes:
    """A picture of a webtoon: a colour all over, a line down the middle that
    runs on into the next picture, and bubbles along it."""
    width, height = 800, 2400
    image = Image.new("RGB", (width, height), colour)
    draw = ImageDraw.Draw(image)
    draw.rectangle((width // 2 - 3, 0, width // 2 + 3, height), fill=(245, 245, 240))
    for at in range(300, height, 600):
        draw.rounded_rectangle((width // 2 - 56, at - 50, width // 2 + 56, at + 50), radius=36,
                               fill=(250, 250, 250), outline=(24, 24, 24), width=5)
        draw.text((width // 2, at), f"{number}.{at // 600 + 1}", fill=(24, 24, 24), font=_font(40), anchor="mm")
    for at in range(150, height, 300):
        draw.ellipse((22, at - 10, 42, at + 10), fill=(245, 245, 240))
        draw.ellipse((width - 42, at - 10, width - 22, at + 10), fill=(245, 245, 240))
    return _png(image)


def _png(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def _info(**said: str) -> bytes:
    body = "".join(f"<{key}>{value}</{key}>" for key, value in said.items())
    return f'<?xml version="1.0"?><ComicInfo>{body}</ComicInfo>'.encode("utf-8")


def _cbz(path: Path, files: dict[str, bytes]) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as z:
        for name, data in files.items():
            z.writestr(name, data)


def _convert(source: Path, target: Path) -> None:
    """Convert the comic in ``source`` and put its folder at ``target``."""
    with tempfile.TemporaryDirectory() as tmp:
        comic = open_comic(source)
        try:
            result = write_comic(comic, Path(tmp), ComicOptions(trim=False))
        finally:
            comic.close()
        meta = result.path / "meta.txt"
        lines = meta.read_text(encoding="utf-8").split("\n")
        # the same files whenever and with whichever version they are made
        lines = [f"downloaded: {DATE}" if line.startswith("downloaded: ") else line
                 for line in lines if not line.startswith("generator: ")]
        meta.write_bytes("\n".join(lines).encode("utf-8"))
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(result.path, target)
    print(f"{target.relative_to(ROOT)}: {result.chapters} chapters, {result.pages} pages, "
          f"{result.size / 1000:.0f} kB, read {result.reading}")


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)

        # pages, right to left.  Chapter 1: a cover, two pages, one picture of
        # two facing pages (the right-hand one, 4, is read first) and a last
        # page; chapter 2: three pages
        series = work / "Paper Lanterns"
        series.mkdir()
        said = {"Writer": AUTHOR, "Manga": "YesAndRightToLeft",
                "Summary": "A few drawn pages, used to demonstrate the reader."}
        _cbz(series / "1.cbz", {
            "01.png": page(1, 240), "02.png": page(2, 208), "03.png": page(3, 176),
            "04-05.png": two_pages((5, 144), (4, 112)), "06.png": page(6, 80),
            "ComicInfo.xml": _info(Title="The Lantern", **said)})
        _cbz(series / "2.cbz", {
            "01.png": page(1, 48), "02.png": page(2, 112), "03.png": page(3, 208),
            "ComicInfo.xml": _info(Title="The River", **said)})
        _convert(series, TESTS / "sample_comic")

        # one strip, read downwards
        _cbz(work / "Night Tide.cbz", {
            "1.png": strip((40, 120, 140), 1), "2.png": strip((230, 180, 90), 2), "3.png": strip((30, 40, 90), 3),
            "ComicInfo.xml": _info(Writer=AUTHOR, Summary="Three tall pictures that join into one strip, "
                                                          "used to demonstrate the reader.")})
        _convert(work / "Night Tide.cbz", TESTS / "sample_webtoon")
    return 0


if __name__ == "__main__":
    sys.exit(main())
