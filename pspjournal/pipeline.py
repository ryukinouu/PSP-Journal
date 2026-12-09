"""The download pipeline shared by the GUI and the command line.

    work link / saved file     ->  HTML  ->  Work     ->  story folder
    listing link / saved page  ->  HTML  ->  Catalog  ->  catalog file

Both are written where they are read: on the PSP's memory stick.  Nothing is
kept on the computer, unless the memory stick cannot be written to.

Making a catalog is part of Raven Suite Pro (see :mod:`pspjournal.pro`);
stories are not.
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
from .pro import catalogs_allowed, pro_message

__all__ = ["Job", "ProRequiredError", "parse_inputs", "run_job"]

StatusCallback = Callable[[str], None]


class ProRequiredError(AO3Error):
    """A catalog was asked for, and this computer has no Raven Suite Pro for it."""


def _require_catalogs() -> None:
    if not catalogs_allowed():
        raise ProRequiredError(pro_message())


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
            pages: int = DEFAULT_PAGES, catalog_root: Optional[Path] = None,
            fallback_root: Optional[Path] = None,
            still_there: Optional[Callable[[], bool]] = None) -> Union[BundleResult, CatalogResult]:
    """Download (or read) one work and write its story folder - or, for a
    listing, read up to ``pages`` pages of it and write a catalog.

    A story folder goes into ``out_root``: the PSP's books folder.  A catalog
    goes into ``catalog/`` under ``catalog_root`` (under ``out_root`` if that
    is not given): on the PSP, the folder that holds the books folder.

    If that cannot be written (the PSP was unplugged, the memory stick is
    full) and there is a ``fallback_root``, a folder on the computer, the
    result is written there instead, so that what was fetched from AO3 is not
    lost; its ``kept_back`` then says why.  ``still_there`` is asked just
    before writing whether the PSP is where it was: a memory stick's drive
    letter may by then belong to something else, or to nothing.

    Raises :class:`pspjournal.ao3.AO3Error` with a message fit to show the user:
    :class:`ProRequiredError` for a catalog without Raven Suite Pro, before
    anything is fetched.
    """
    say = on_status or (lambda msg: None)
    if job.error:
        raise AO3Error(job.error)
    catalog_root = out_root if catalog_root is None else catalog_root

    def save_catalog(catalog: Catalog) -> CatalogResult:
        return _kept(lambda root: _save_catalog(catalog, root, options, say), catalog_root,
                     fallback_root, still_there)

    if job.listing is not None:
        _require_catalogs()
        fetcher = fetcher or Fetcher(on_status=say)
        catalog = build_catalog(job.listing, fetcher, pages, on_status=say, on_progress=on_progress)
        return save_catalog(catalog)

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
                _require_catalogs()
                page = parse_listing(soup)
                catalog = Catalog(page.title, "", page.blurbs, total=page.total, pages=1,
                                  skipped=page.skipped, complete=not page.next_url)
                return save_catalog(catalog)
    else:
        assert job.work_id is not None
        fetcher = fetcher or Fetcher(on_status=say)
        html, url = fetcher.get_work_html(job.work_id, allow_adult=allow_adult)

    say("Converting for the PSP...")
    work = parse_work(html, url)
    result = _kept(lambda root: write_bundle(work, root, options, progress=on_progress),
                   out_root, fallback_root, still_there)
    say(f"Saved “{result.title}” ({result.chapters} chapters, {result.words:,} words).")
    return result


def _kept(write: Callable[[Path], Union[BundleResult, CatalogResult]], root: Path,
          fallback_root: Optional[Path],
          still_there: Optional[Callable[[], bool]]) -> Union[BundleResult, CatalogResult]:
    """Write to ``root``; if that fails and there is somewhere else, write there."""
    try:
        if still_there is not None and not still_there():
            raise OSError("the PSP is no longer connected")
        return write(root)
    except OSError as exc:
        if fallback_root is None:
            raise AO3Error(f"Could not write to {root}: {exc.strerror or exc}") from exc
        why = exc.strerror or str(exc)
    try:
        result = write(fallback_root)
    except OSError as exc:
        raise AO3Error(f"Could not write to {root} ({why}), nor to {fallback_root}: "
                       f"{exc.strerror or exc}") from exc
    result.kept_back = why
    return result


def _save_catalog(catalog: Catalog, out_root: Path, options: BundleOptions,
                  say: StatusCallback) -> CatalogResult:
    result = write_catalog(catalog, out_root, options.ascii_punctuation)
    say(f"Saved the catalog “{result.name}” ({result.works} works).")
    return result
