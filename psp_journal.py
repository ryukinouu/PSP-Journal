#!/usr/bin/env python3
"""PSP-Journal: ebooks and Archive of Our Own stories for the PSP reader.

Run with no arguments to open the desktop app:

    python psp_journal.py

or give it links (or files saved with AO3's Download > HTML button) to work
from the command line.  Stories are written straight onto the PSP: the one
that is connected, or the memory stick named with --send-to:

    python psp_journal.py https://archiveofourown.org/works/61971136
    python psp_journal.py saved_story.html --send-to E:\\
    python psp_journal.py saved_story.html --send-to /media/$USER/PSP     (Linux; macOS: /Volumes/...)

A book that is on the computer goes the same way: an EPUB, a Kindle book
without copy protection (.mobi, .azw3), a FictionBook (.fb2), a Word document
(.docx), a text or Markdown file, a saved web page:

    python psp_journal.py "Frankenstein.epub" notes.txt

--requests fetches the stories that were asked for on the PSP:

    python psp_journal.py --requests

A link to a page that lists works (a tag, a search, bookmarks) makes a
catalog to browse on the PSP, of as many of its pages as --pages says.

The Pro version also converts comics (pspjournal/edition.py).

With -o the story folders are written to a folder on the computer instead
(and, with --send-to as well, copied to the PSP from there).

The same program is also packaged so that it needs no Python (see
psp_journal.spec): PSP-Journal.exe for Windows, PSP-Journal-linux-x86_64 for
Linux and PSP-Journal.app for macOS.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pspjournal import edition
from pspjournal.catalog import DEFAULT_PAGES, MAX_PAGES
from pspjournal.console import borrow_console


def _cli(args: argparse.Namespace) -> int:
    from pspjournal.ao3 import AO3Error, WorkNotFoundError
    from pspjournal.bundle import BundleOptions, read_meta
    from pspjournal.fetch import DEFAULT_USER_AGENT, Fetcher
    from pspjournal.library import (find_memory_sticks, read_requests, remove_request,
                                    resolve_books_dir, send_catalog, send_comic, send_to_psp)
    from pspjournal.pipeline import CatalogResult, ComicResult, Job, parse_inputs, run_job

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    jobs: list[Job] = []
    for item in args.links:
        path = Path(item)
        if path.is_file() or path.is_dir():     # (a folder of pictures is a comic: the Pro version's)
            jobs.append(Job(label=path.name, file=path))
        else:
            jobs += parse_inputs(item)

    # Where to write.  The library is on the PSP: with nothing said, the PSP
    # that is connected.  -o names a folder on the computer instead.
    out_root = Path(args.output) if args.output else None
    books = resolve_books_dir(Path(args.send_to)) if args.send_to else None
    if books is None and (out_root is None or args.requests):
        sticks = find_memory_sticks()
        if not sticks:
            print("No PSP found. Connect it with its USB cable and choose USB Connection in its "
                  "Settings menu, or name its memory stick with --send-to."
                  + ("" if args.requests else " (With -o DIR the stories go to a folder instead.)"))
            return 2
        books = resolve_books_dir(sticks[0])
        print(f"The PSP is at {sticks[0]}")
    requested: set[str] = set()
    if args.requests:
        # the stories asked for on the PSP
        for request in read_requests(books):
            requested.add(request.work_id)
            jobs.append(Job(label=request.label, work_id=request.work_id))
        print(f"The PSP asks for {len(requested)} stor{'y' if len(requested) == 1 else 'ies'}.")

    last = [""]

    def status(message: str) -> None:
        # countdown messages overwrite each other instead of scrolling
        end = "\r" if "Retrying in" in message else "\n"
        pad = " " * max(0, len(last[0]) - len(message))
        print("  " + message + pad, end=end, flush=True)
        last[0] = message if end == "\r" else ""

    fetcher = Fetcher(user_agent=args.user_agent or DEFAULT_USER_AGENT, on_status=status)
    options = BundleOptions(include_notes=not args.no_notes, ascii_punctuation=args.ascii)
    # what the jobs go by: --pages, and the Pro version's --reading
    more = {"pages": max(1, min(args.pages, MAX_PAGES)),
            **(edition.pro("cli").job_options(args) if edition.PRO else {})}

    failures = 0
    for job in jobs:
        print(f"[{job.label}]")
        try:
            if out_root is not None:
                result = run_job(job, out_root, options, fetcher=fetcher,
                                 allow_adult=args.adult, on_status=status, **more)
            else:
                # straight onto the PSP: stories into books/, a catalog next to it
                result = run_job(job, books, options, fetcher=fetcher, allow_adult=args.adult,
                                 on_status=status, catalog_root=books.parent, **more)
        except AO3Error as exc:
            failures += 1
            print(f"  FAILED: {exc}")
            if isinstance(exc, WorkNotFoundError) and job.work_id in requested:
                # deleted or hidden since the catalog was made: asking again will not help
                remove_request(books, job.work_id)
                print("  taken off the PSP's list of requests")
            continue
        except KeyboardInterrupt:
            print("\n  Cancelled.")
            return 130
        print(f"  -> {result.path}")
        for warning in result.warnings:
            print(f"  note: {warning}")
        try:
            if out_root is None:
                if not isinstance(result, (CatalogResult, ComicResult)):
                    # a story that was asked for on the PSP no longer is
                    remove_request(books, read_meta(result.path).get("work_id", ""))
            elif books is not None:
                if isinstance(result, ComicResult):
                    dest = send_comic(result.path, books)
                elif isinstance(result, CatalogResult):
                    dest = send_catalog(result.path, books)
                else:
                    dest = send_to_psp(result.path, books)  # (this takes it off the requests too)
                print(f"  copied to {dest}")
        except OSError as exc:
            failures += 1
            print(f"  FAILED: could not write to the PSP: {exc.strerror or exc}")
    return 1 if failures else 0


# What the help says after the options.
USAGE = ("A link to a page that lists works makes a catalog for the reader's Browse screen, of as "
         "many of its pages as --pages says, and --requests fetches the stories that were asked "
         "for there.")


def main(argv: list[str] | None = None) -> int:
    borrow_console()
    if argv is None and sys.platform == "darwin":
        # (older macOS gives an app started from the Finder a -psn_... argument)
        argv = [arg for arg in sys.argv[1:] if not arg.startswith("-psn_")]
    parser = argparse.ArgumentParser(
        description=("Put ebooks" + (", comics (manga, manhwa, manhua, webtoons)" if edition.PRO else "")
                     + " and AO3 fanfiction on a PSP, in its reader's format. With no links or files, "
                     "opens the desktop app." + ("" if edition.PRO else " " + edition.PRO_LINE)),
        epilog=USAGE + (" " + edition.pro("cli").USAGE if edition.PRO else ""))
    parser.add_argument("links", nargs="*",
                        help="AO3 work links / ids, .html files saved from AO3, or books: EPUB, Kindle "
                             "(.mobi, .azw3), FictionBook (.fb2), Word (.docx), text, Markdown, web pages; "
                             "links to pages that list works (a tag, a search, bookmarks: these make a "
                             "catalog to browse on the PSP)"
                             + ("; or comics: CBZ files, or a folder of pictures or of chapters"
                                if edition.PRO else ""))
    parser.add_argument("--version", action="version", version="PSP-Journal " + edition.VERSION)
    parser.add_argument("-o", "--output", metavar="DIR",
                        help="write the story folders to this folder on the computer, not to the PSP")
    parser.add_argument("--adult", action="store_true",
                        help="confirm you are willing to view works AO3 marks as adult content")
    parser.add_argument("--ascii", action="store_true",
                        help="flatten curly quotes, dashes and ellipses to plain ASCII")
    parser.add_argument("--no-notes", action="store_true",
                        help="leave out author's notes and chapter summaries")
    parser.add_argument("--send-to", metavar="DIR",
                        help="the PSP's memory stick (or PPSSPP's memstick folder) to write to; "
                             "without it, the PSP that is connected is used")
    parser.add_argument("--pages", type=int, default=DEFAULT_PAGES, metavar="N",
                        help="how many pages of a listing a catalog takes, twenty works to a page "
                             "and one request each (default: %(default)s, at most 25)")
    if edition.PRO:
        edition.pro("cli").add_arguments(parser)
    parser.add_argument("--requests", action="store_true",
                        help="download the stories that were asked for on the PSP (in the reader's "
                             "Browse screen), onto the PSP")
    parser.add_argument("--user-agent", help="override the User-Agent sent to AO3")
    # opens the app and closes it again (the Pro version converts a comic drawn
    # on the spot first): the check CI makes on the packaged program
    parser.add_argument("--self-test", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    if args.self_test:
        try:
            from pspjournal.gui import self_test
            return (edition.pro("cli").self_test() if edition.PRO else 0) or self_test()
        except Exception:                                             # noqa: BLE001
            # report and exit: the packaged program would otherwise put up an
            # error dialog and wait for someone to close it
            import traceback
            traceback.print_exc()
            return 1
    if not args.links and not args.requests:
        from pspjournal import display
        why = display.missing()
        if why:                         # (before Tk and CustomTkinter are even loaded)
            print(display.message(why), file=sys.stderr)
            return 2
        from pspjournal.gui import run
        return run(Path(args.output) if args.output else None)
    return _cli(args)


if __name__ == "__main__":
    sys.exit(main())
