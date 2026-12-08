"""Draw the images the PSP's menu shows for the reader, and the downloader's own pictures.

    ICON0.PNG    144x80   the icon in the Game list
    PIC1.PNG     480x272  the backdrop shown behind the menu when it is selected
    app.ico      16-256   the desktop app's window and executable icon
    tile-N.png            the same tile for the top of the app's window, one per display scaling

All of them are Raven Suite's picture of this app: its tile (a book, in ink, on
the app's colour; tools/make_icon.py draws it) on the suite's ink, lit from the
top left in the app's colour as its page in the hub is.  Drawn from scratch with
Pillow and the project's own fonts, so there are no third-party art assets to
license.

    python tools/make_art.py
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_icon  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "psp_reader" / "assets"
FONTS = ASSETS / "fonts"
APP_ASSETS = ROOT / "pspjournal" / "assets"
APP_ICON = APP_ASSETS / "app.ico"
TILE_SIZES = (60, 75, 90, 105, 120, 150, 180)       # pspjournal/gui.py picks the nearest

APP = "read"                                        # this app in the hub's catalog
ACCENT_HEX, GLYPH = make_icon.APPS[APP]


def rgb(color: str) -> tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


# the suite's colours (raven-suite: src/theme.css)
INK0, INK1 = rgb("#07080c"), rgb("#0b0d13")
TEXT, TEXT2, TEXT3 = rgb("#eef0f6"), rgb("#adb3c4"), rgb("#7d8498")
ACCENT = rgb(ACCENT_HEX)


def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS / name), size)


def ink(size: tuple[int, int], light_at: tuple[float, float] = (0.18, 0.0),
        reach: tuple[float, float] = (0.7, 1.0), strength: float = 0.2) -> Image.Image:
    """The page: ink, darker towards the bottom, with the app's colour as light from above.

    A little ordered noise keeps the soft light from banding on a 16-bit screen.
    """
    w, h = size
    img = Image.new("RGB", size)
    px = img.load()
    for y in range(h):
        t = y / max(1, h - 1)
        base = [INK1[i] + (INK0[i] - INK1[i]) * t for i in range(3)]
        for x in range(w):
            away = math.hypot((x + 0.5 - light_at[0] * w) / (reach[0] * w),
                              (y + 0.5 - light_at[1] * h) / (reach[1] * h))
            part = strength * max(0.0, 1 - away / 0.7)
            dither = ((x * 7 + y * 13) % 5 - 2) * 0.5
            px[x, y] = tuple(max(0, min(255, round(base[i] + (ACCENT[i] - base[i]) * part + dither)))
                             for i in range(3))
    return img


def tile(side: int) -> Image.Image:
    """The app's tile, edge to edge in a square of `side` pixels."""
    return Image.frombytes("RGBA", (side, side), make_icon.tile(side, ACCENT_HEX, GLYPH, margin=0))


def line_art(size: tuple[int, int], left: float, top: float, side: float, weight: float) -> Image.Image:
    """The app's glyph as a large line drawing: a mask the size of the picture."""
    scale = 3                                   # draw large, then shrink: free anti-aliasing
    mask = Image.new("L", (size[0] * scale, size[1] * scale), 0)
    draw = ImageDraw.Draw(mask)
    half = weight * scale / 2
    for path in make_icon.GLYPHS[GLYPH]:
        for line in make_icon.flatten(path):
            points = [((left + x * side / 24) * scale, (top + y * side / 24) * scale) for x, y in line]
            draw.line(points, fill=255, width=round(weight * scale), joint="curve")
            for x, y in (points[0], points[-1]):        # round ends, as the hub draws them
                draw.ellipse((x - half, y - half, x + half, y + half), fill=255)
    return mask.resize(size, Image.LANCZOS)


def make_icon0() -> Image.Image:
    """The Game list's icon: the tile, and the name set beside it."""
    img = ink((144, 80), strength=0.24)
    art = tile(52)
    img.paste(art, (14, 14), art)
    draw = ImageDraw.Draw(img)
    draw.text((77, 22), "P S P", font=font("ReaderSans-Bold.ttf", 9), fill=TEXT3)
    draw.text((76, 34), "Journal", font=font("ReaderSans-Bold.ttf", 17), fill=TEXT)
    return img


def make_backdrop() -> Image.Image:
    """Behind the menu: the glyph, large and faint, to the right; the menu's own text sits on the left."""
    size = (480, 272)
    img = ink(size, strength=0.22)
    art = line_art(size, left=262, top=18, side=250, weight=7)
    img.paste(Image.new("RGB", size, ACCENT), (0, 0), art.point(lambda v: v * 22 // 100))

    draw = ImageDraw.Draw(img)
    mark = tile(34)
    img.paste(mark, (30, 176), mark)
    draw.text((74, 178), "PSP-Journal", font=font("ReaderSans-Bold.ttf", 25), fill=TEXT)
    draw.text((31, 222), "Stories from the Archive, offline.", font=font("ReaderSans-Regular.ttf", 13),
              fill=TEXT2)
    return img


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    for name, image in (("ICON0.PNG", make_icon0()), ("PIC1.PNG", make_backdrop())):
        path = ASSETS / name
        image.save(path, optimize=True)
        print(f"{path.relative_to(ROOT)}  {image.size[0]}x{image.size[1]}  {path.stat().st_size} bytes")

    APP_ASSETS.mkdir(parents=True, exist_ok=True)
    data, _ = make_icon.ico(APP)
    APP_ICON.write_bytes(data)
    print(f"{APP_ICON.relative_to(ROOT)}  {len(data)} bytes")
    for old in APP_ASSETS.glob("tile-*.png"):
        old.unlink()
    for side in TILE_SIZES:
        tile(side).save(APP_ASSETS / f"tile-{side}.png", optimize=True)
    print(f"{APP_ASSETS.relative_to(ROOT)}  tile-N.png for N in {TILE_SIZES}")


if __name__ == "__main__":
    main()
