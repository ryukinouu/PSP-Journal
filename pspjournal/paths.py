"""Where the downloader keeps its files.

Stories are not among them: they are written straight onto the PSP's memory
stick (see ``library.py``).  What is kept on the computer is a downloaded
reader, the preferences, and - only when the PSP could not be written to - a
story waiting to be moved over.

Run from a checkout (``python psp_journal.py``) everything stays inside the
checkout: a waiting story in ``output/``, a downloaded reader in
``dist/latest/``.

The packaged program (``psp_journal.spec``) has no checkout.  It is a single
file that unpacks itself into a temporary folder and deletes that folder
when it exits, so nothing may be kept beside the code: a waiting story goes
to the user's Documents folder, and everything else to the per-user settings
folder.

Until December 2026 the library was a folder on the computer, and before
that the project was called AO3-PSP.  Folders from both times are still
found: their stories are offered to be moved to the PSP, and the preferences
are copied over once.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

__all__ = ["FROZEN", "CHECKOUT", "ICON", "settings_dir", "documents_dir",
           "default_library", "computer_libraries", "downloads_root"]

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
    """The folder on the computer for a story that could not be written to the PSP.

    It was the library itself while that was kept on the computer.
    """
    if not FROZEN:
        return CHECKOUT / "output"
    documents = documents_dir()
    library, old = documents / LIBRARY_NAME, documents / OLD_LIBRARY_NAME
    # stories downloaded under the old name stay where their owner knows them
    return old if old.is_dir() and not library.exists() else library


def computer_libraries(chosen: str = "") -> list[Path]:
    """Every folder on the computer that may hold stories from before.

    ``chosen`` is the library folder of the preferences, if one was ever
    set.  The folder for waiting stories comes first; the others are the
    places a library was kept in earlier days.
    """
    folders = [Path(chosen)] if chosen else []
    folders.append(default_library())
    if FROZEN:
        documents = documents_dir()
        folders += [documents / LIBRARY_NAME, documents / OLD_LIBRARY_NAME]
    unique: list[Path] = []
    for folder in folders:
        if all(os.path.normcase(os.path.abspath(folder)) != os.path.normcase(os.path.abspath(seen))
               for seen in unique):
            unique.append(folder)
    return unique


def downloads_root() -> Path:
    """The folder under which a downloaded reader is kept (``dist/latest/EBOOT.PBP``)."""
    return settings_dir() if FROZEN else CHECKOUT
