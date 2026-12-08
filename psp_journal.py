#!/usr/bin/env python3
"""PSP-Journal: download Archive of Our Own stories for the PSP reader.

Run with no arguments to open the desktop app:

    python psp_journal.py

or give it links (or files saved with AO3's Download > HTML button) to work
from the command line:

    python psp_journal.py https://archiveofourown.org/works/61971136
    python psp_journal.py saved_story.html --send-to E:\\

A link to a page that lists works makes a catalog for the reader's Browse
screen, and --requests fetches the stories that were asked for there:

    python psp_journal.py "https://archiveofourown.org/tags/Fluff/works" --pages 2 --send-to E:\\
    python psp_journal.py --requests --send-to E:\\

The same program is also packaged as a single executable that needs no Python
(PSP-Journal.exe; see psp_journal.spec).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pspjournal.console import borrow_console
from pspjournal.paths import default_library


def _cli(args: argparse.Namespace) -> int:
    from pspjournal.ao3 import AO3Error, WorkNotFoundError
    from pspjournal.bundle import BundleOptions
    from pspjournal.catalog import MAX_PAGES, CatalogResult
    from pspjournal.fetch import DEFAULT_USER_AGENT, Fetcher
    from pspjournal.library import (read_requests, remove_request, resolve_books_dir, send_catalog,
                                send_to_psp)
    from pspjournal.pipeline import Job, parse_inputs, run_job

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    jobs: list[Job] = []
    for item in args.links:
        path = Path(item)
        if path.is_file():
            jobs.append(Job(label=path.name, file=path))
        else:
            jobs += parse_inputs(item)

    books = resolve_books_dir(Path(args.send_to)) if args.send_to else None
    requested: set[str] = set()
    if args.requests:
        # the stories asked for in the reader's Browse screen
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
    out_root = Path(args.output)
    pages = max(1, min(args.pages, MAX_PAGES))

    failures = 0
    for job in jobs:
        print(f"[{job.label}]")
        try:
            result = run_job(job, out_root, options, fetcher=fetcher,
                             allow_adult=args.adult, on_status=status, pages=pages)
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
        if books is not None:
            if isinstance(result, CatalogResult):
                dest = send_catalog(result.path, books)
            else:
                dest = send_to_psp(result.path, books)      # (a story that was asked for is no longer)
            print(f"  copied to {dest}")
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    borrow_console()
    parser = argparse.ArgumentParser(
        description="Download AO3 stories into the PSP reader's format. "
                    "With no links, opens the desktop app.")
    parser.add_argument("links", nargs="*",
                        help="AO3 work links / ids, links to pages that list works (a tag, a search, "
                             "bookmarks: these make a catalog to browse on the PSP), or .html files "
                             "saved from AO3")
    parser.add_argument("-o", "--output", default=str(default_library()),
                        help="library folder to write stories into (default: %(default)s)")
    parser.add_argument("--adult", action="store_true",
                        help="confirm you are willing to view works AO3 marks as adult content")
    parser.add_argument("--ascii", action="store_true",
                        help="flatten curly quotes, dashes and ellipses to plain ASCII")
    parser.add_argument("--no-notes", action="store_true",
                        help="leave out author's notes and chapter summaries")
    parser.add_argument("--send-to", metavar="DIR",
                        help="also copy each story or catalog to this memory stick (or PPSSPP "
                             "memstick folder)")
    parser.add_argument("--pages", type=int, default=5, metavar="N",
                        help="how many pages of a listing a catalog takes, twenty works to a page "
                             "and one request each (default: %(default)s, at most 25)")
    parser.add_argument("--requests", action="store_true",
                        help="with --send-to: download the stories that were asked for in the "
                             "reader's Browse screen, and send them over")
    parser.add_argument("--user-agent", help="override the User-Agent sent to AO3")
    # opens the app and closes it again: the check CI makes on the packaged program
    parser.add_argument("--self-test", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    if args.self_test:
        try:
            from pspjournal.gui import self_test
            return self_test()
        except Exception:                                             # noqa: BLE001
            # report and exit: the packaged program would otherwise put up an
            # error dialog and wait for someone to close it
            import traceback
            traceback.print_exc()
            return 1
    if args.requests and not args.send_to:
        parser.error("--requests needs --send-to: the memory stick that holds the requests")
    if not args.links and not args.requests:
        from pspjournal.gui import run
        return run(Path(args.output))
    return _cli(args)


if __name__ == "__main__":
    sys.exit(main())
