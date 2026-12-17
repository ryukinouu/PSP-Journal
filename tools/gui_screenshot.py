#!/usr/bin/env python3
"""Developer helper: open the desktop app, take a picture of its window, and quit.

    python tools/gui_screenshot.py out.png [--sample | --psp DIR] [--psp-label TEXT]
                                           [--computer DIR] [--links TEXT]

Used to produce the README screenshots and to eyeball layout changes.  It runs
with throw-away settings, so it never touches your real preferences, and it
never looks at a PSP that happens to be connected: the library in the picture
is a folder standing in for a memory stick (--psp), or none at all.

The README's picture:

    python tools/gui_screenshot.py docs/screenshots/downloader.png --sample --psp-label E: --links https://archiveofourown.org/works/61971136

On Windows the window is asked to paint itself into a bitmap, so the picture
holds the app and nothing else, whatever is on the screen at the time.
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def window_picture(app):
    """The contents of the app's window as a PIL image."""
    from PIL import Image

    app.update_idletasks()
    if sys.platform != "win32":
        # elsewhere: copy the part of the screen the window covers
        from PIL import ImageGrab

        x, y = app.winfo_rootx(), app.winfo_rooty()
        return ImageGrab.grab(bbox=(x, y, x + app.winfo_width(), y + app.winfo_height()))

    import ctypes
    from ctypes import wintypes

    class BitmapInfoHeader(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("width", wintypes.LONG), ("height", wintypes.LONG),
                    ("planes", wintypes.WORD), ("bit_count", wintypes.WORD),
                    ("compression", wintypes.DWORD), ("size_image", wintypes.DWORD),
                    ("x_pels_per_meter", wintypes.LONG), ("y_pels_per_meter", wintypes.LONG),
                    ("colors_used", wintypes.DWORD), ("colors_important", wintypes.DWORD)]

    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
    # handles are pointer-sized: say so, or they are cut to 32 bits
    user32.GetDC.restype = wintypes.HDC
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                                ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]

    frame = int(app.wm_frame(), 16)             # the window Windows knows; Tk's own is inside it
    rect = wintypes.RECT()
    user32.GetClientRect(frame, ctypes.byref(rect))
    width, height = rect.right - rect.left, rect.bottom - rect.top
    if width <= 0 or height <= 0:
        raise OSError("the window has no size yet")

    window_dc = user32.GetDC(frame)
    memory_dc = gdi32.CreateCompatibleDC(window_dc)
    bitmap = gdi32.CreateCompatibleBitmap(window_dc, width, height)
    try:
        previous = gdi32.SelectObject(memory_dc, bitmap)
        client_only, full_content = 1, 2        # PW_CLIENTONLY, PW_RENDERFULLCONTENT
        painted = user32.PrintWindow(frame, memory_dc, client_only | full_content)
        gdi32.SelectObject(memory_dc, previous)
        if not painted:
            raise OSError("the window did not paint itself (PrintWindow failed)")
        header = BitmapInfoHeader(ctypes.sizeof(BitmapInfoHeader), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        pixels = ctypes.create_string_buffer(width * height * 4)
        if gdi32.GetDIBits(memory_dc, bitmap, 0, height, pixels, ctypes.byref(header), 0) != height:
            raise OSError("could not read the picture back (GetDIBits failed)")
    finally:
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(memory_dc)
        user32.ReleaseDC(frame, window_dc)
    return Image.frombuffer("RGB", (width, height), pixels.raw, "raw", "BGRX", 0, 1)


def sample_stick(folder: Path) -> Path:
    """A memory stick with the reader and three stories on it - and, where the Pro
    version's samples are, two comics, a catalog and two requests."""
    from pspjournal.bundle import BundleOptions
    from pspjournal.library import Request, resolve_books_dir, write_requests
    from pspjournal.pipeline import Job, run_job

    books = resolve_books_dir(folder)
    books.mkdir(parents=True)
    (books.parent / "EBOOT.PBP").write_bytes(b"\0PBP")
    tests = ROOT / "psp_reader" / "tests"
    for name in ("site_multichapter.html", "site_oneshot.html"):
        run_job(Job(name, file=ROOT / "tests" / "fixtures" / name), books, BundleOptions(),
                catalog_root=books.parent)
    shutil.copytree(tests / "sample_story", books / "The_Keeper_of_Harrow_Point")
    more = ROOT / "pro" / "psp_reader" / "tests"
    if more.is_dir():
        shutil.copytree(more / "sample_comic", books.parent / "comics" / "Paper_Lanterns")
        shutil.copytree(more / "sample_webtoon", books.parent / "comics" / "Night_Tide")
        (books.parent / "catalog").mkdir()
        shutil.copy2(more / "sample_catalog" / "Works_in_Lighthouses.txt", books.parent / "catalog")
        write_requests(books, [Request("4000000002", "Salt and Signal Fires"),
                               Request("4000000003", "Low Water")])
    return folder


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("out", type=Path)
    ap.add_argument("--links", default="", help="text to pre-fill in the links box")
    ap.add_argument("--psp", type=Path,
                    help="folder to use as the memory stick (its requests.txt brings up the button for them)")
    ap.add_argument("--sample", action="store_true",
                    help="make a memory stick from the sample story, comics and catalog and the test pages")
    ap.add_argument("--psp-label", default="",
                    help="what to show as the memory stick, such as E: (keeps the real path out)")
    ap.add_argument("--free", default="1.4 GB free",
                    help="with --psp-label: what to show as the room left on it")
    ap.add_argument("--computer", type=Path,
                    help="folder of stories still on the computer, from when the library was kept there")
    args = ap.parse_args()

    from pspjournal import gui
    from pspjournal.gui import App, Settings

    gui.find_memory_sticks = lambda: []         # the picture is of a stand-in, never of a real PSP

    with tempfile.TemporaryDirectory() as tmp:
        stick = sample_stick(Path(tmp) / "stick") if args.sample else args.psp
        settings = Settings(Path(tmp) / "settings.json")
        settings.data.update(psp_dir=str(stick or ""))
        app = App(output_dir=args.computer or Path(tmp) / "computer", settings=settings)
        if args.links:
            app.links.insert("1.0", args.links)

        failure = []

        def take() -> None:
            try:
                if stick and args.psp_label:
                    root = args.psp_label.rstrip("\\/")
                    app.target_menu.set(f"{root}\\  (memory stick)")
                    app.target_label.configure(
                        text=app.target_label.cget("text").replace(str(stick), root))
                    app.shelf_label.configure(
                        text=re.sub(r"[\d.,]+ (GB|MB) free", args.free, app.shelf_label.cget("text")))
                    app.update()
                window_picture(app).save(args.out)
            except Exception as exc:                                  # noqa: BLE001
                failure.append(exc)
            app.destroy()

        app.after(1800, take)
        app.mainloop()
    if failure:
        print(f"no picture: {failure[0]}")
        return 1
    print(f"saved {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
