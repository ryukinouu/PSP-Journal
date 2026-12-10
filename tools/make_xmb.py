"""Draws what the PSP's game menu shows for a Raven Suite app, in the style of the app's card in
the Raven Suite hub:

    ICON0.PNG    144x80   the icon in the game list: the tile, the name under it, the symbol
                          large and faint on the right
    PIC1.PNG     480x272  the picture behind the menu while the app is chosen: the symbol large
                          and faint on the right, the tile, name and a line about the app at the
                          bottom left

Both on the suite's ink, lit from the top left in the app's colour as its card in the hub is.
The same file is in each Raven Suite app that has a PSP part (PSP-Journal, PSP-Recalibrate and
PSP-Controller), so that they look alike; tools/make_icon.py, beside it, draws the tile. The
text is set in Reader Sans (Atkinson Hyperlegible Next), which each of them has.

    python tools/make_xmb.py APP FONTS OUT     writes OUT/ICON0.PNG and OUT/PIC1.PNG
    (APP: read, calibrate or control; FONTS: the folder with ReaderSans-Bold.ttf and
    ReaderSans-Regular.ttf)
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_icon  # noqa: E402

# The app's name on the PSP (as at the top of the app itself), and a line about it.
TEXTS = {
    "read": ("Journal", "Stories from the Archive, offline."),
    "calibrate": ("Recalibrate", "A drifting stick, corrected in every game."),
    "control": ("Controller", "Play PC games with your PSP."),
}


def rgb(color: str) -> tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


# the suite's colours (raven-suite: src/theme.css)
INK0, INK1 = rgb("#07080c"), rgb("#0b0d13")
TEXT, TEXT2, TEXT3 = rgb("#eef0f6"), rgb("#adb3c4"), rgb("#7d8498")


class Art:
    def __init__(self, app: str, fonts: Path):
        self.accent_hex, self.glyph = make_icon.APPS[app]
        self.accent = rgb(self.accent_hex)
        self.name, self.line = TEXTS[app]
        self.fonts = fonts

    def font(self, bold: bool, size: int) -> ImageFont.FreeTypeFont:
        name = "ReaderSans-Bold.ttf" if bold else "ReaderSans-Regular.ttf"
        return ImageFont.truetype(str(self.fonts / name), size)

    def ink(self, size: tuple[int, int], strength: float) -> Image.Image:
        """The page: ink, darker towards the bottom, with the app's colour as light from the top
        left. A little ordered noise keeps the soft light from banding on the PSP's screen."""
        w, h = size
        img = Image.new("RGB", size)
        px = img.load()
        for y in range(h):
            t = y / max(1, h - 1)
            base = [INK1[i] + (INK0[i] - INK1[i]) * t for i in range(3)]
            for x in range(w):
                away = math.hypot((x + 0.5 - 0.18 * w) / (0.7 * w), (y + 0.5) / h)
                part = strength * max(0.0, 1 - away / 0.7)
                dither = ((x * 7 + y * 13) % 5 - 2) * 0.5
                px[x, y] = tuple(max(0, min(255, round(base[i] + (self.accent[i] - base[i]) * part + dither)))
                                 for i in range(3))
        return img

    def tile(self, side: int) -> Image.Image:
        """The app's tile, edge to edge in a square of `side` pixels."""
        return Image.frombytes("RGBA", (side, side), make_icon.tile(side, self.accent_hex, self.glyph, margin=0))

    def symbol(self, img: Image.Image, left: float, top: float, side: float, weight: float, opacity: float) -> None:
        """The app's symbol as a large, faint line drawing in its colour, as on its card."""
        scale = 3                                   # drawn large, then made smaller: smooth edges
        w, h = img.size
        mask = Image.new("L", (w * scale, h * scale), 0)
        draw = ImageDraw.Draw(mask)
        half = weight * scale / 2
        for path in make_icon.GLYPHS[self.glyph]:
            for line in make_icon.flatten(path):
                points = [((left + x * side / 24) * scale, (top + y * side / 24) * scale) for x, y in line]
                draw.line(points, fill=255, width=round(weight * scale), joint="curve")
                for x, y in (points[0], points[-1]):        # round ends, as the hub draws them
                    draw.ellipse((x - half, y - half, x + half, y + half), fill=255)
        mask = mask.resize((w, h), Image.LANCZOS).point(lambda v: round(v * opacity))
        img.paste(Image.new("RGB", (w, h), self.accent), (0, 0), mask)

    def place_tile(self, img: Image.Image, side: int, at: tuple[int, int]) -> None:
        """The tile with a soft shadow under it, as the hub lifts it off its card."""
        shadow = Image.new("L", img.size, 0)
        r = side * 0.24
        ImageDraw.Draw(shadow).rounded_rectangle(
            (at[0], at[1] + side * 0.08, at[0] + side, at[1] + side * 1.08), radius=r, fill=150)
        shadow = shadow.filter(ImageFilter.GaussianBlur(side * 0.12))
        img.paste(Image.new("RGB", img.size, (0, 0, 0)), (0, 0), shadow)
        art = self.tile(side)
        img.paste(art, at, art)

    def icon0(self) -> Image.Image:
        img = self.ink((144, 80), strength=0.30)
        self.symbol(img, left=78, top=-6, side=84, weight=4.2, opacity=0.30)
        self.place_tile(img, 30, (11, 10))
        draw = ImageDraw.Draw(img)
        # One size for every app's name, the size at which the longest, Recalibrate, fits
        size = 20
        while max(self.font(True, size).getlength(name) for name, _ in TEXTS.values()) > 144 - 2 * 11:
            size -= 1
        draw.text((11, 70), self.name, font=self.font(True, size), fill=TEXT, anchor="ls")
        return img

    def pic1(self) -> Image.Image:
        img = self.ink((480, 272), strength=0.22)
        self.symbol(img, left=262, top=18, side=250, weight=7, opacity=0.22)
        self.place_tile(img, 34, (30, 176))
        draw = ImageDraw.Draw(img)
        draw.text((74, 178), self.name, font=self.font(True, 25), fill=TEXT)
        draw.text((31, 222), self.line, font=self.font(False, 13), fill=TEXT2)
        return img


def write(app: str, fonts: Path, out: Path) -> None:
    art = Art(app, fonts)
    out.mkdir(parents=True, exist_ok=True)
    for name, image in (("ICON0.PNG", art.icon0()), ("PIC1.PNG", art.pic1())):
        path = out / name
        image.save(path, optimize=True)
        print(f"{path}  {image.size[0]}x{image.size[1]}  {path.stat().st_size} bytes")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    write(sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]))
