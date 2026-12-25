# Part of PSP-Journal Pro. Copyright (C) 2026 Mahir Hassan. Licensed under GPL-3.0-or-later (see LICENSE).
"""The job that is the Pro version's: a comic.  :func:`pspjournal.pipeline.run_job`
hands it over.  It asks first whether Raven Suite Pro is on for this computer
(:mod:`.entitlement`), before anything is converted.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from pspjournal.ao3 import AO3Error
from pspjournal.pipeline import ComicResult, ProRequiredError

from .comic import is_comic_folder, open_comic
from .comicpack import ComicOptions, write_comic
from .entitlement import comics_allowed, pro_message

__all__ = ["run_comic"]

StatusCallback = Callable[[str], None]


def _require_comics() -> None:
    if not comics_allowed():
        raise ProRequiredError(pro_message("Manga and webtoons"))


def run_comic(path: Path, comics_root: Path, options: Optional[ComicOptions], say: StatusCallback,
              on_progress: Optional[Callable[[int, int], None]],
              still_there: Optional[Callable[[], bool]]) -> ComicResult:
    """Convert the comic in ``path`` (a CBZ file or a folder) into ``comics_root``."""
    if path.is_dir() and not is_comic_folder(path):
        raise AO3Error(f"No pictures were found in the folder {path.name}. A folder "
                       "is read as a comic: pictures, or folders or CBZ files of them.")
    _require_comics()
    try:
        with open(path, "rb") as fh:
            head = b"" if path.is_dir() else fh.read(8)
    except OSError:
        head = b""
    if head.startswith(b"Rar!") or head.startswith(b"7z\xbc\xaf"):
        raise AO3Error(f"{path.name} is a RAR or 7z archive (CBR, CB7). PSP-Journal reads CBZ: "
                       "unpack it and add the folder, or pack it again as a zip.")
    comic = open_comic(path)
    try:
        if still_there is not None and not still_there():
            raise AO3Error("The PSP is no longer connected: connect it and add the comic again.")
        say("Converting the pictures for the PSP...")
        try:
            result = write_comic(comic, comics_root, options, on_progress=on_progress, on_status=say)
        except OSError as exc:
            raise AO3Error(f"Could not write to {comics_root}: {exc.strerror or exc}") from exc
    finally:
        comic.close()
    how = {"down": "read downwards", "rtl": "pages from right to left",
           "ltr": "pages from left to right"}[result.reading]
    say(f"Saved “{result.title}” ({result.chapters} chapter{'s' if result.chapters != 1 else ''}, "
        f"{result.pages:,} pages, {result.size / 1e6:.1f} MB; {how}).")
    return result
