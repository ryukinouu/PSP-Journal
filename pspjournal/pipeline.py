"""The download pipeline shared by the GUI and the command line.

    work link / saved file     ->  HTML  ->  Work     ->  story folder
    a book in a file           ->           Work     ->  story folder

All are written where they are read: on the PSP's memory stick.  Nothing is
kept on the computer, unless the memory stick cannot be written to.

A book (EPUB, Kindle, FictionBook, Word, plain text, Markdown, a web page) is
read by :mod:`pspjournal.ebook` and becomes a story folder like any other.

Two more kinds of job are the Pro version's (:mod:`pspjournal.edition`): a
link to a page that lists works makes a catalog to browse on the PSP, and a
comic (a CBZ file, or a folder of pictures) goes into ``comics/`` beside the
books.  Such a job is handed to the Pro version where that is what runs, and
is answered with a line about it where it is not.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional, Union

from . import edition
from .ao3 import AO3_HOST, AO3Error, Work, extract_work_id, parse_work
from .bundle import BundleOptions, BundleResult, write_bundle
from .ebook import kind_of, read_book
from .fetch import Fetcher
from .library import COMIC_FOLDER

__all__ = ["Job", "CatalogResult", "ComicResult", "ProRequiredError", "parse_inputs", "run_job"]

StatusCallback = Callable[[str], None]


class ProRequiredError(AO3Error):
    """A catalog or a comic was asked for, and it is not this program's to make:
    it is not the Pro version, or Raven Suite Pro is not on for this computer."""


def _pro(what: str):
    """The Pro version, for a job that is its to do."""
    if not edition.PRO:
        raise ProRequiredError(edition.comes_with_pro(what))
    return edition.pro()


@dataclass
class CatalogResult:
    """What the Pro version's catalog job gives."""
    path: Path
    name: str
    works: int
    total: int = 0
    updated_existing: bool = False
    warnings: list[str] = field(default_factory=list)
    kept_back: str = ""                 # as for a story: see run_job


@dataclass
class ComicResult:
    """What the Pro version's comic job gives."""
    path: Path
    title: str
    author: str
    chapters: int               # in the comic now
    pages: int
    reading: str
    size: int                   # bytes on the memory stick
    added: int = 0              # chapters written this time
    updated_existing: bool = False
    warnings: list[str] = field(default_factory=list)
    kept_back: str = ""         # (never set: a comic is only ever written to where it was asked)

    @property
    def words(self) -> int:     # (what a result is asked for alongside its chapters)
        return 0


@dataclass
class Job:
    """One thing that was asked for: an AO3 work, or a file: a saved HTML page,
    or a book.  In the Pro version also a listing to make a catalog of, and a
    comic (for which ``file`` may be a folder of pictures)."""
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
        listing = edition.pro().listing_url(token) if edition.PRO and not work_id else None
        if work_id:
            if work_id not in seen:
                seen.add(work_id)
                jobs.append(Job(label=f"work {work_id}", work_id=work_id))
        elif listing:
            if listing not in seen:
                seen.add(listing)
                jobs.append(Job(label="catalog of " + edition.pro().describe_listing(listing),
                                listing=listing))
        elif edition.PRO:
            jobs.append(Job(label=token, error="Not an AO3 link to a work, or to a page that "
                                               "lists works (a tag, a search, bookmarks...)."))
        elif AO3_HOST in token.lower():
            # a tag, a search, bookmarks: what the Pro version makes a catalog of
            jobs.append(Job(label=token, error="Not an AO3 link to a work. " + edition.comes_with_pro(
                "Catalogs of the pages that list works")))
        else:
            jobs.append(Job(label=token, error="Not an AO3 link to a work."))
    return jobs


def run_job(job: Job, out_root: Path, options: BundleOptions, fetcher: Optional[Fetcher] = None,
            allow_adult: bool = False, on_status: Optional[StatusCallback] = None,
            on_progress: Optional[Callable[[int, int], None]] = None,
            pages: Optional[int] = None, catalog_root: Optional[Path] = None,
            fallback_root: Optional[Path] = None,
            still_there: Optional[Callable[[], bool]] = None,
            comic_options: object = None,
            ) -> Union[BundleResult, CatalogResult, ComicResult]:
    """Download (or read) one work and write its story folder - or, in the
    Pro version, read up to ``pages`` pages of a listing and write a catalog,
    or convert a comic as ``comic_options`` say.

    A story folder goes into ``out_root``: the PSP's books folder.  A catalog
    goes into ``catalog/`` under ``catalog_root`` (under ``out_root`` if that
    is not given): on the PSP, the folder that holds the books folder.

    If that cannot be written (the PSP was unplugged, the memory stick is
    full) and there is a ``fallback_root``, a folder on the computer, the
    result is written there instead, so that what was fetched from AO3 is not
    lost; its ``kept_back`` then says why.  ``still_there`` is asked just
    before writing whether the PSP is where it was: a memory stick's drive
    letter may by then belong to something else, or to nothing.

    A comic's folder goes into ``comics/`` beside the catalogs.  It is never
    kept on the computer instead: what it was made from is there already.

    Raises :class:`pspjournal.ao3.AO3Error` with a message fit to show:
    :class:`ProRequiredError` for a catalog or a comic that this program does
    not make, before anything is fetched or converted.
    """
    say = on_status or (lambda msg: None)
    if job.error:
        raise AO3Error(job.error)
    catalog_root = out_root if catalog_root is None else catalog_root

    def keep(write: Callable[[Path], CatalogResult]) -> CatalogResult:
        return _kept(write, catalog_root, fallback_root, still_there)

    if job.listing is not None:
        return _pro("Catalogs").run_listing(job.listing, fetcher, pages, options, say, on_progress, keep)

    work: Work
    if job.file is not None:
        say(f"Reading {job.file.name}...")
        # (a folder is read as a comic: pictures, or folders or CBZ files of them)
        kind = "comic" if job.file.is_dir() else kind_of(job.file)
        if kind == "comic":
            return _pro("Manga and webtoons").run_comic(job.file, catalog_root / COMIC_FOLDER,
                                                      comic_options, say, on_progress, still_there)
        if kind != "html":
            # a book - or a file that is none, which read_book says in its own words
            work = read_book(job.file, kind)
        else:
            try:
                html = job.file.read_bytes()
            except OSError as exc:
                raise AO3Error(f"Could not read {job.file.name}: {exc.strerror or exc}") from exc
            if edition.PRO:
                # a listing page saved from the browser makes a catalog, one page long
                catalog = edition.pro().run_saved_listing(html, options, say, keep)
                if catalog is not None:
                    return catalog
            elif b"blurb" in html and b'id="workskin"' not in html and _from_ao3(html):
                _pro("Catalogs")                # a page of AO3's that lists works and is none
            if _from_ao3(html):
                work = parse_work(html, "")     # (a page of AO3's that is no story says why)
            else:
                work = read_book(job.file, kind)    # any other web page is a book
    else:
        assert job.work_id is not None
        fetcher = fetcher or Fetcher(on_status=say)
        html, url = fetcher.get_work_html(job.work_id, allow_adult=allow_adult)
        work = parse_work(html, url)

    say("Converting for the PSP...")
    result = _kept(lambda root: write_bundle(work, root, options, progress=on_progress),
                   out_root, fallback_root, still_there)
    say(f"Saved “{result.title}” ({result.chapters} chapter{'s' if result.chapters != 1 else ''}, "
        f"{result.words:,} words).")
    return result


def _from_ao3(html: bytes) -> bool:
    """Is this saved page one of AO3's (a story, or what AO3 showed in its place)?"""
    return (b'id="workskin"' in html or (b'id="preface"' in html and b'id="chapters"' in html)
            or b"archiveofourown.org" in html or b"Archive of Our Own" in html)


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
