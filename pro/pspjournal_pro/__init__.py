# Part of PSP-Journal Pro. Copyright (C) 2026 Mahir Hassan. Licensed under GPL-3.0-or-later (see LICENSE).
"""PSP-Journal Pro: what the Pro version adds to the downloader.

    comic.py        a comic in a CBZ file or a folder: its chapters and their pictures
    comicpack.py    every page scaled and cut for the screen -> meta.txt, cNNN.pjc
    entitlement.py  Raven Suite Pro: is it switched on for this computer
    jobs.py         the jobs :mod:`pspjournal.pipeline` hands over
    window.py       the choices these add to the window
    cli.py          and to the command line
    reader/         the Pro version of the reader, as the packaged program carries it

:mod:`pspjournal.edition` finds this package where it is beside ``pspjournal``.
"""

from pathlib import Path
from typing import Optional

from .jobs import run_comic

__all__ = ["run_comic", "reader"]


def reader() -> Optional[Path]:
    """The Pro version of the reader that came with this program, if it did."""
    path = Path(__file__).resolve().parent / "reader" / "EBOOT.PBP"
    return path if path.is_file() else None
