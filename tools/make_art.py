"""Draw the images the PSP's menu shows for the reader, and the downloader's own pictures.

    ICON0.PNG    144x80   the icon in the Game list
    PIC1.PNG     480x272  the backdrop shown behind the menu when it is selected
    app.ico      16-256   the desktop app's window and executable icon
    tile-N.png            the same tile for the top of the app's window, one per display scaling

All of them are Raven Suite's picture of this app: its tile (a book, in ink, on
the app's colour; tools/make_icon.py draws it). The PSP's two are drawn by
tools/make_xmb.py, alike in every Raven Suite app with a PSP part, as the app's
card in the hub. Drawn from scratch with Pillow and the project's own fonts, so
there are no third-party art assets to license.

    python tools/make_art.py
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_icon  # noqa: E402
import make_xmb  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "psp_reader" / "assets"
FONTS = ASSETS / "fonts"
APP_ASSETS = ROOT / "pspjournal" / "assets"
APP_ICON = APP_ASSETS / "app.ico"
TILE_SIZES = (60, 75, 90, 105, 120, 150, 180)       # pspjournal/gui.py picks the nearest

APP = "read"                                        # this app in the hub's catalog
ACCENT_HEX, GLYPH = make_icon.APPS[APP]


def tile(side: int) -> Image.Image:
    """The app's tile, edge to edge in a square of `side` pixels."""
    return Image.frombytes("RGBA", (side, side), make_icon.tile(side, ACCENT_HEX, GLYPH, margin=0))


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    make_xmb.write(APP, FONTS, ASSETS)          # alike in every Raven Suite app with a PSP part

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
