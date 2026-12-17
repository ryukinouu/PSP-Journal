"""The display the window is opened on (Linux and the like).

The window is Tk's.  On Linux Tk draws through X11: on an X11 desktop that
is the desktop itself, on a Wayland desktop it is XWayland, which GNOME, KDE
Plasma and the other common Wayland desktops provide.  This module tells,
before Tk is asked, whether there is a display to open at all, and how much
the desktop enlarges things, which Tk does not find out by itself there.

Nothing here needs Tk, so the command line can use it too.
"""

from __future__ import annotations

import os
import re
import sys
from typing import Mapping, Optional

__all__ = ["NoDisplayError", "missing", "message", "x_resources", "xft_dpi", "desktop_scale"]


class NoDisplayError(RuntimeError):
    """The window cannot be opened: there is no display to open it on."""


def missing(environ: Optional[Mapping[str, str]] = None, system: Optional[str] = None) -> Optional[str]:
    """Why no window can be opened, if that is plain before trying; None otherwise.

    Windows and macOS always have their own display.  Elsewhere Tk needs an
    X server, whose address is in DISPLAY - XWayland's too, in a Wayland
    session.
    """
    environ = os.environ if environ is None else environ
    system = sys.platform if system is None else system
    if system in ("win32", "darwin") or environ.get("DISPLAY"):
        return None
    if environ.get("WAYLAND_DISPLAY"):
        return "this Wayland session offers no XWayland: DISPLAY is not set"
    return "DISPLAY is not set"


def message(why: str, program: str = "") -> str:
    """What to say on the terminal when the window cannot be opened."""
    program = program or os.path.basename(sys.argv[0] or "") or "psp_journal.py"
    return (f"PSP-Journal's window needs a graphical desktop, and none could be opened ({why}).\n"
            "On a Wayland desktop the window is shown through XWayland, which GNOME, KDE Plasma "
            "and most other Wayland desktops provide; if yours does not, install XWayland or "
            "switch it on.\n"
            "The command line works without any display, for example:\n"
            f"  {program} LINK --send-to /path/to/the/memory/stick\n"
            f"  {program} --help")


def x_resources() -> str:
    """The X server's resources (what ``xrdb -query`` prints), or "" if they cannot be had."""
    try:
        import ctypes

        xlib = ctypes.CDLL("libX11.so.6")
        xlib.XOpenDisplay.restype = ctypes.c_void_p
        xlib.XOpenDisplay.argtypes = [ctypes.c_char_p]
        xlib.XResourceManagerString.restype = ctypes.c_char_p
        xlib.XResourceManagerString.argtypes = [ctypes.c_void_p]
        xlib.XCloseDisplay.argtypes = [ctypes.c_void_p]
        display = xlib.XOpenDisplay(None)
        if not display:
            return ""
        try:
            text = xlib.XResourceManagerString(display) or b""
        finally:
            xlib.XCloseDisplay(display)
        return text.decode("utf-8", "replace")
    except (OSError, AttributeError, ValueError):
        return ""


def xft_dpi(resources: str) -> Optional[float]:
    """The ``Xft.dpi`` in the X resources, if it is there and sensible.

    Desktops that want X11 programs to scale say so with it (192 is twice
    96), on X11 and through XWayland alike; where the desktop enlarges such
    windows itself it leaves it at 96.  Tk's text follows it by itself:
    Tk turns a size in pixels into points with its own idea of the screen
    (``tk scaling``), and Xft turns the points back into pixels with this.
    """
    found = re.search(r"^\*?Xft\.dpi:\s*([0-9]+(?:\.[0-9]+)?)\s*$", resources, re.M)
    if not found:
        return None
    dpi = float(found.group(1))
    return dpi if 72 <= dpi <= 384 else None


def desktop_scale(resources: str, environ: Mapping[str, str]) -> float:
    """How much larger than at 96 dpi a Linux desktop draws: 1, 1.25, 2, ...

    Tk's widgets do not scale by themselves on Linux, and through XWayland
    Tk is told 96 dpi whatever the screen.  The desktop's ``Xft.dpi`` says
    how much to scale (see :func:`xft_dpi`).  Without it, GDK_SCALE or
    QT_SCALE_FACTOR count, if someone set them.  Anything odd is 1.
    """
    scale = 0.0
    dpi = xft_dpi(resources)
    if dpi is not None:
        scale = dpi / 96
    elif not re.search(r"^\*?Xft\.dpi:", resources, re.M):
        for name in ("GDK_SCALE", "QT_SCALE_FACTOR"):
            try:
                scale = float(environ.get(name, ""))
                break
            except ValueError:
                pass
    if not 0.75 <= scale <= 4:              # (also not a number at all)
        return 1.0
    return round(scale * 4) / 4
