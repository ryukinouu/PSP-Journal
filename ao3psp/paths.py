"""Where the downloader keeps its files.

Run from a checkout (``python fetch_ao3.py``) everything stays inside the
checkout: stories in ``output/``, a downloaded reader in ``dist/latest/``.

The packaged program (``fetch_ao3.spec``) has no checkout.  It is a single
file that unpacks itself into a temporary folder and deletes that folder
when it exits, so nothing may be kept beside the code: stories go to the
user's Documents folder, and everything else to the per-user settings folder.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

__all__ = ["FROZEN", "CHECKOUT", "ICON", "settings_dir", "documents_dir",
           "default_library", "downloads_root"]

# True inside the packaged program (PyInstaller sets sys.frozen).
FROZEN = bool(getattr(sys, "frozen", False))

# The repository root.  Inside the packaged program this is the temporary
# folder it unpacked into: fine for reading bundled files, never for writing.
CHECKOUT = Path(__file__).resolve().parent.parent

ICON = Path(__file__).resolve().parent / "assets" / "app.ico"

LIBRARY_NAME = "AO3 Stories"


def settings_dir() -> Path:
    """The per-user folder for preferences and other files nobody opens by hand."""
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    # (the project's name before it gained its hyphen: kept, so that the
    # preferences of an earlier version are still found)
    return base / "AO3PSP"


def documents_dir() -> Path:
    """The user's Documents folder, wherever it lives (OneDrive moves it)."""
    if sys.platform == "win32":
        import ctypes

        csidl_personal = 0x0005
        buffer = ctypes.create_unicode_buffer(260)
        try:
            found = ctypes.windll.shell32.SHGetFolderPathW(None, csidl_personal, None, 0, buffer) == 0
        except OSError:
            found = False
        if found and buffer.value:
            return Path(buffer.value)
    documents = Path.home() / "Documents"
    return documents if documents.is_dir() else Path.home()


def default_library() -> Path:
    """Where stories are written until the user chooses another folder."""
    if FROZEN:
        return documents_dir() / LIBRARY_NAME
    return CHECKOUT / "output"


def downloads_root() -> Path:
    """The folder under which a downloaded reader is kept (``dist/latest/EBOOT.PBP``)."""
    return settings_dir() if FROZEN else CHECKOUT
