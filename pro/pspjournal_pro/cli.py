# Part of PSP-Journal Pro. Copyright (C) 2026 Mahir Hassan. Licensed under GPL-3.0-or-later (see LICENSE).
"""What the Pro version adds to the command line (psp_journal.py)."""

from __future__ import annotations

import argparse
import sys

from pspjournal import __version__
from pspjournal.library import reader_is_pro, reader_version, version_tuple

from . import reader
from .comicpack import ComicOptions
from .comicpack import self_test as comics_self_test

__all__ = ["USAGE", "add_arguments", "job_options", "self_test"]

USAGE = ("A comic (a manga, a manhwa, a manhua, a webtoon) goes the same way as a book: a CBZ file, "
         "or a folder of pictures or of chapters; --reading says how it is read.")


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--reading", choices=("auto", "down", "rtl", "ltr"), default="auto",
                        help="how a comic is read: down (a webtoon's strip), rtl (a manga's pages, "
                             "right to left) or ltr (pages left to right). auto goes by the file "
                             "and its pictures (default)")


def job_options(args: argparse.Namespace) -> dict:
    """What :func:`pspjournal.pipeline.run_job` is given for these arguments."""
    reading = {"down": "down", "rtl": "rtl", "ltr": "ltr"}.get(args.reading, "")
    return {"comic_options": ComicOptions(reading=reading)}


def self_test() -> int:
    """What a packaged build is checked for: what comics need, and the reader
    that comes with the program, which has to be this version's."""
    failed = comics_self_test()
    if failed:
        return failed
    eboot = reader()
    if eboot is None:
        if getattr(sys, "frozen", False):
            print("self-test failed: no reader app came with this program")
            return 1
        return 0                # (from the source: the reader is built and copied in for packaging)
    if not reader_is_pro(eboot) or reader_version(eboot) != version_tuple(__version__):
        print(f"self-test failed: the reader app that came with this program is not PSP-Journal {__version__} Pro")
        return 1
    print(f"self-test passed: the reader app that comes along is PSP-Journal {__version__} Pro")
    return 0
