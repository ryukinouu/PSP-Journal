"""Where the downloader keeps its files.

Run from a checkout (``python psp_journal.py``) everything stays inside the
checkout: stories in ``output/``, a downloaded reader in ``dist/latest/``.

The packaged program (``psp_journal.spec``) has no checkout.  It is a single
file that unpacks itself into a temporary folder and deletes that folder
when it exits, so nothing may be kept beside the code: stories go to the
user's Documents folder, and everything else to the per-user settings folder.

The project was called AO3-PSP before it was PSP-Journal.  Folders made
under the old name are still found: the library keeps being used where it
is, and the preferences are copied over once.
"""

from __future__ import annotations

import os
import shutil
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

SETTINGS_NAME = "PSP-Journal"
LIBRARY_NAME = "PSP-Journal"
# what the same folders were called when the project was AO3-PSP
OLD_SETTINGS_NAME = "AO3PSP"
OLD_LIBRARY_NAME = "AO3 Stories"


def _settings_base() -> Path:
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


def settings_dir() -> Path:
    """The per-user folder for preferences and other files nobody opens by hand.

    The first time it is asked for, what an AO3-PSP of earlier days kept in
    its own folder is copied here; that folder is left as it is.
    """
    base = _settings_base()
    folder, old = base / SETTINGS_NAME, base / OLD_SETTINGS_NAME
    if not folder.exists() and old.is_dir():
        try:
            shutil.copytree(old, folder)
        except OSError:
            pass                      # preferences are a convenience, never fatal
    return folder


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
    if not FROZEN:
        return CHECKOUT / "output"
    documents = documents_dir()
    library, old = documents / LIBRARY_NAME, documents / OLD_LIBRARY_NAME
    # stories downloaded under the old name stay where their owner knows them
    return old if old.is_dir() and not library.exists() else library


def downloads_root() -> Path:
    """The folder under which a downloaded reader is kept (``dist/latest/EBOOT.PBP``)."""
    return settings_dir() if FROZEN else CHECKOUT
