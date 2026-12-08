"""The download pipeline shared by the GUI and the command line.

    work link / saved file     ->  HTML  ->  Work     ->  story folder
    listing link / saved page  ->  HTML  ->  Catalog  ->  catalog file
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Union

from bs4 import BeautifulSoup

from .ao3 import AO3Error, extract_work_id, parse_work
from .bundle import BundleOptions, BundleResult, write_bundle
from .catalog import (DEFAULT_PAGES, Catalog, CatalogResult, build_catalog, describe_listing,
                      listing_url, looks_like_listing, parse_listing, write_catalog)
from .fetch import Fetcher

__all__ = ["Job", "parse_inputs", "run_job"]

StatusCallback = Callable[[str], None]


@dataclass
class Job:
    """One thing the user asked for: an AO3 work, a listing to make a catalog
    of, or a saved HTML file holding either."""
    label: str
    work_id: Optional[str] = None
    file: Optional[Path] = None
    listing: Optional[str] = None       # address of the listing's first page
    error: Optional[str] = None         # set when the input could not be understood


def parse_inputs(text: str) -> list[Job]:
    """Turn pasted text (links separated by white space) into jobs."""
    jobs: list[Job] = []
    seen: set[str] = set()
    for token in text.split():
        token = token.strip("<>\"',;")
        if not token:
            continue
        work_id = extract_work_id(token)
        listing = None if work_id else listing_url(token)
        if work_id:
            if work_id not in seen:
                seen.add(work_id)
                jobs.append(Job(label=f"work {work_id}", work_id=work_id))
        elif listing:
            if listing not in seen:
                seen.add(listing)
                jobs.append(Job(label="catalog of " + describe_listing(listing), listing=listing))
        else:
            jobs.append(Job(label=token, error="Not an AO3 link to a work, or to a page that "
                                               "lists works (a tag, a search, bookmarks...)."))
    return jobs


def run_job(job: Job, out_root: Path, options: BundleOptions, fetcher: Optional[Fetcher] = None,
            allow_adult: bool = False, on_status: Optional[StatusCallback] = None,
            on_progress: Optional[Callable[[int, int], None]] = None,
            pages: int = DEFAULT_PAGES) -> Union[BundleResult, CatalogResult]:
    """Download (or read) one work and write its story folder - or, for a
    listing, read up to ``pages`` pages of it and write a catalog.

    Raises :class:`pspjournal.ao3.AO3Error` with a message fit to show the user.
    """
    say = on_status or (lambda msg: None)
    if job.error:
        raise AO3Error(job.error)

    if job.listing is not None:
        fetcher = fetcher or Fetcher(on_status=say)
        catalog = build_catalog(job.listing, fetcher, pages, on_status=say, on_progress=on_progress)
        return _save_catalog(catalog, out_root, options, say)

    if job.file is not None:
        say(f"Reading {job.file.name}...")
        try:
            html = job.file.read_bytes()
        except OSError as exc:
            raise AO3Error(f"Could not read {job.file.name}: {exc.strerror or exc}") from exc
        url = ""
        # a listing page saved from the browser makes a catalog, one page long
        # (the quick look first: a long story is not parsed twice to find out)
        if b"blurb" in html and b'id="workskin"' not in html and b'id="preface"' not in html:
            soup = BeautifulSoup(html, "html.parser")
            if looks_like_listing(soup):
                page = parse_listing(soup)
                catalog = Catalog(page.title, "", page.blurbs, total=page.total, pages=1,
                                  skipped=page.skipped, complete=not page.next_url)
                return _save_catalog(catalog, out_root, options, say)
    else:
        assert job.work_id is not None
        fetcher = fetcher or Fetcher(on_status=say)
        html, url = fetcher.get_work_html(job.work_id, allow_adult=allow_adult)

    say("Converting for the PSP...")
    work = parse_work(html, url)
    result = write_bundle(work, out_root, options, progress=on_progress)
    say(f"Saved “{result.title}” ({result.chapters} chapters, {result.words:,} words).")
    return result


def _save_catalog(catalog: Catalog, out_root: Path, options: BundleOptions,
                  say: StatusCallback) -> CatalogResult:
    result = write_catalog(catalog, out_root, options.ascii_punctuation)
    say(f"Saved the catalog “{result.name}” ({result.works} works).")
    return result
