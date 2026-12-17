"""Catalogs: lists of works to browse on the PSP, made from AO3 listing pages.

A *listing* is any AO3 page that shows works as "blurbs": the works of a tag,
a search, somebody's works or bookmarks, a series, a collection.  A catalog
keeps what the blurbs say - title, author, tags, summary, statistics - and
none of the stories themselves, so a hundred works fit in about 150 KB.

    listing link  ->  pages of blurbs  ->  Catalog  ->  catalog/<name>.txt

On the PSP the reader lists a catalog, shows each work's page, and lets its
owner ask for stories.  Those requests come back in ``requests.txt`` (see
:mod:`pspjournal.library`) and are downloaded the next time the PSP is connected.

The file format is described in docs/FORMAT.md.  Parsing here never touches
the network; :func:`build_catalog` does, through :class:`pspjournal.fetch.Fetcher`,
one request per page of the listing and only as many pages as it was asked for.
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import parse_qsl, unquote, urlencode, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup
from bs4.element import Tag

from . import FORMAT_VERSION
from .ao3 import AO3_HOST, AO3Error, RestrictedWorkError
from .convert import Block, BlockStyle, Converter, Inline, render_blocks
from .library import CATALOG_FOLDER, CatalogInfo, catalog_head as _read_head, list_catalogs
from .bundle import BundleOptions
from .fetch import Fetcher
from .pipeline import CatalogResult
from .textnorm import Normalizer, slugify

__all__ = [
    "Blurb", "ListingPage", "Catalog", "CatalogResult", "CatalogInfo", "NotAListingError",
    "listing_url", "describe_listing", "looks_like_listing", "parse_listing", "build_catalog",
    "render_catalog", "write_catalog", "read_catalog", "list_catalogs",
    "CATALOG_FOLDER", "DEFAULT_PAGES", "MAX_PAGES", "MAX_WORKS", "WORKS_PER_PAGE",
    "run_listing", "run_saved_listing",
]

WORKS_PER_PAGE = 20             # what AO3 puts on one page of a listing
DEFAULT_PAGES = 5
MAX_PAGES = 25                  # the reader stops at 2,000 works; this stays well inside
MAX_WORKS = 2000                # what the reader lists of one catalog (CATALOG_MAX_WORKS)

StatusCallback = Callable[[str], None]
ProgressCallback = Callable[[int, int], None]

_AO3_LINK = re.compile(
    r"^(?:https?://)?(?:[\w-]+\.)*"
    r"(?:archiveofourown\.(?:org|com|net|gay)|ao3\.org|archive\.transformativeworks\.org)"
    r"(?P<rest>[/?#]\S*)?$",
    re.I,
)
_WORK_HREF = re.compile(r"/works/(\d+)")
_SPACES = re.compile(r"\s+")
_RANGE_OF = re.compile(r"^[\d,]+\s*-\s*[\d,]+\s+of\s+", re.I)
_LEADING_COUNT = re.compile(r"^([\d,]+)\s+(?=\S)")
_FOUND = re.compile(r"([\d,]+)\s+Found", re.I)
_MONTHS = {name: number for number, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_WORK_TAG = re.compile(r"^\{work=(\d+)\}\s*$")


class NotAListingError(AO3Error):
    """The link or page does not list works."""


@dataclass
class Blurb:
    """What a listing says about one work."""
    work_id: str
    title: str = "Untitled"
    authors: list[str] = field(default_factory=list)
    fandoms: list[str] = field(default_factory=list)
    rating: str = ""
    warnings: list[str] = field(default_factory=list)
    categories: list[str] = field(default_factory=list)
    relationships: list[str] = field(default_factory=list)
    characters: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    series: list[str] = field(default_factory=list)
    summary: Optional[Tag] = None
    language: str = ""
    updated: str = ""                   # YYYY-MM-DD, or as AO3 wrote it
    complete: Optional[bool] = None
    words: int = 0
    chapters: str = ""                  # "3/10", "5/?", "1/1"
    kudos: int = 0
    comments: int = 0
    bookmarks: int = 0
    hits: int = 0

    @property
    def author(self) -> str:
        return ", ".join(self.authors) if self.authors else "Anonymous"


@dataclass
class ListingPage:
    title: str
    blurbs: list[Blurb] = field(default_factory=list)
    next_url: str = ""
    total: int = 0                      # works in the whole listing, when the page says
    skipped: int = 0                    # entries that are not works (series, external links)


@dataclass
class Catalog:
    name: str
    source: str                         # the listing's address; "" for an imported file
    blurbs: list[Blurb] = field(default_factory=list)
    total: int = 0                      # what the listing says it holds, on AO3
    pages: int = 0
    skipped: int = 0
    complete: bool = True               # False when the listing goes on past what was read

    @property
    def size(self) -> int:
        """How many works the whole listing has: what was read if that was
        all of it (the listing's own count includes things that are not
        works), otherwise what AO3 says."""
        return len(self.blurbs) if self.complete else max(self.total, len(self.blurbs))


# ---------------------------------------------------------------------------
# links
# ---------------------------------------------------------------------------

_LISTS = ("works", "bookmarks")
_USER_LISTS = ("works", "bookmarks", "gifts")


def _listing_path(segments: list[str]) -> Optional[list[str]]:
    """The path of a page that lists works, or None.  A page about a tag, a
    person or a collection stands for that one's works."""
    n = len(segments)
    head = segments[0].lower() if segments else ""
    if head == "tags" and n >= 2:
        if n == 2:
            return segments + ["works"]
        if n == 3 and segments[2].lower() in _LISTS:
            return segments
    elif head == "users" and n >= 2:
        rest = segments[2:]
        if rest[:1] == ["pseuds"] and len(rest) >= 2:
            rest = rest[2:]
        if not rest:
            return segments + ["works"]
        if len(rest) == 1 and rest[0].lower() in _USER_LISTS:
            return segments
    elif head == "collections" and n >= 2:
        if n == 2:
            return segments + ["works"]
        if n == 3 and segments[2].lower() in _LISTS:
            return segments
    elif head == "series" and n == 2 and segments[1].isdigit():
        return segments
    elif head in _LISTS:
        if n == 1 or (n == 2 and segments[1].lower() == "search"):
            return segments
    return None


def listing_url(text: str) -> Optional[str]:
    """The address to fetch for a pasted listing link, or None if it is not one.

    The page number is dropped (a catalog always starts at the first page);
    filters and sort order are kept, since they decide what the listing holds.

    >>> listing_url("archiveofourown.org/tags/Fluff/works?page=3")
    'https://archiveofourown.org/tags/Fluff/works'
    """
    match = _AO3_LINK.match(text.strip())
    if not match:
        return None
    parts = urlsplit(f"https://{AO3_HOST}" + (match.group("rest") or "/"))
    path = _listing_path([s for s in parts.path.split("/") if s])
    if path is None:
        return None
    query = [(k, v) for k, v in parse_qsl(parts.query) if k != "page"]
    return urlunsplit(("https", AO3_HOST, "/" + "/".join(path), urlencode(query), ""))


def describe_listing(url: str) -> str:
    """A short label for a listing link: "tags/Fluff/works"."""
    parts = urlsplit(url)
    label = unquote(parts.path).strip("/")
    for code, char in (("*s*", "/"), ("*a*", "&"), ("*d*", "."), ("*q*", "?"), ("*h*", "#")):
        label = label.replace(code, char)       # how AO3 spells these inside a tag's address
    return label + (" (filtered)" if parts.query else "")


def _on_ao3(url: str) -> bool:
    return bool(_AO3_LINK.match(url))


# ---------------------------------------------------------------------------
# reading a listing page
# ---------------------------------------------------------------------------

def _text(el: Optional[Tag]) -> str:
    if el is None:
        return ""
    return _SPACES.sub(" ", el.get_text(" ", strip=True)).strip()


def _classes(el: Optional[Tag]) -> list[str]:
    return list(el.get("class") or []) if el is not None else []


def _number(text: str) -> int:
    digits = re.sub(r"[^\d]", "", text)
    return int(digits) if digits else 0


def _iso_date(text: str) -> str:
    """'30 Nov 2026' -> '2026-11-30'; anything else is kept as written."""
    m = re.fullmatch(r"\s*(\d{1,2})\s+([A-Za-z]{3})[a-z]*\.?\s+(\d{4})\s*", text)
    if m and m.group(2).lower() in _MONTHS:
        return f"{int(m.group(3)):04d}-{_MONTHS[m.group(2).lower()]:02d}-{int(m.group(1)):02d}"
    return text.strip()


def _is_blurb(li: Tag) -> bool:
    classes = _classes(li)
    return "blurb" in classes and ("work" in classes or "bookmark" in classes)


def _blurb(li: Tag) -> Optional[Blurb]:
    """One ``li.blurb``; None if it is not a work (a bookmarked series, an
    external link, a work hidden in an unrevealed collection)."""
    header = li.find("div", class_="header") or li
    heading = header.find("h4", class_="heading")
    link = heading.find("a", href=_WORK_HREF) if heading is not None else None
    if link is None:
        return None
    blurb = Blurb(work_id=_WORK_HREF.search(link["href"]).group(1), title=_text(link) or "Untitled")

    authors = [_text(a) for a in heading.find_all("a", rel="author")]
    blurb.authors = [a for a in authors if a]

    fandoms = header.find("h5", class_="fandoms")
    if fandoms is not None:
        blurb.fandoms = [t for t in (_text(a) for a in fandoms.find_all("a")) if t]

    # the four squares: rating, warnings, category, finished or not
    square_warnings = ""
    required = header.find("ul", class_="required-tags")
    if required is not None:
        for span in required.find_all("span", class_="text"):
            kind = _classes(span.parent)
            value = _text(span)
            if "rating" in kind:
                blurb.rating = value
            elif "warnings" in kind:
                square_warnings = value
            elif "category" in kind:
                blurb.categories = [c.strip() for c in value.split(",") if c.strip()]
            elif "iswip" in kind:
                blurb.complete = "complete-yes" in kind
    date = header.find("p", class_="datetime")
    if date is not None:
        blurb.updated = _iso_date(_text(date))

    # the work's own tags; a bookmark adds a second list (class "meta") with the bookmarker's
    for tags in li.find_all("ul", class_="tags"):
        if "meta" in _classes(tags):
            continue
        for item in tags.find_all("li"):
            kind, value = _classes(item), _text(item)
            if not value:
                continue
            if "warnings" in kind:
                blurb.warnings.append(value)
            elif "relationships" in kind:
                blurb.relationships.append(value)
            elif "characters" in kind:
                blurb.characters.append(value)
            elif "freeforms" in kind:
                blurb.tags.append(value)
        break
    if not blurb.warnings and square_warnings:
        blurb.warnings = [square_warnings]

    summary = li.find("blockquote", class_="summary")
    if summary is not None and summary.get_text(strip=True):
        blurb.summary = summary
    series = li.find("ul", class_="series")
    if series is not None:
        blurb.series = [t for t in (_text(item) for item in series.find_all("li")) if t]

    stats = li.find("dl", class_="stats")
    if stats is not None:
        for dd in stats.find_all("dd"):
            kind, value = _classes(dd), _text(dd)
            if "language" in kind:
                blurb.language = value
            elif "words" in kind:
                blurb.words = _number(value)
            elif "chapters" in kind:
                blurb.chapters = _SPACES.sub("", value)
            elif "kudos" in kind:
                blurb.kudos = _number(value)
            elif "comments" in kind:
                blurb.comments = _number(value)
            elif "bookmarks" in kind:
                blurb.bookmarks = _number(value)
            elif "hits" in kind:
                blurb.hits = _number(value)
    if blurb.complete is None:
        m = re.fullmatch(r"(\d+)/(\d+)", blurb.chapters)
        if m:
            blurb.complete = m.group(1) == m.group(2)
        elif blurb.chapters.endswith("/?"):
            blurb.complete = False
    return blurb


def _listing_title(soup: BeautifulSoup, url: str) -> tuple[str, int]:
    """What to call the listing, and how many works it says it has in all."""
    main = soup.find(id="main") or soup
    heading = _text(main.find("h2", class_="heading"))
    path = urlsplit(url).path.lower()
    query = dict(parse_qsl(urlsplit(url).query))
    total = 0

    if "/search" in path or heading.lower() in ("search results", "works search", "bookmark search"):
        for h in main.find_all(["h3", "h4"], class_="heading"):
            m = _FOUND.search(_text(h))
            if m:
                total = _number(m.group(1))
                break
        asked = (query.get("work_search[query]") or query.get("bookmark_search[bookmarkable_query]")
                 or query.get("bookmark_search[bookmark_query]") or "").strip()
        return (f"Search: {asked}" if asked else "Search results"), total

    title = _RANGE_OF.sub("", heading)
    m = _LEADING_COUNT.match(title)
    if m:
        total = _number(m.group(1))
        title = title[m.end():]
    if title and (path.startswith("/series/") or main.find("ul", class_="series") is not None
                  and main.find("dl", class_="series") is not None):
        title = "Series: " + title
    if not title:
        title = re.sub(r"\s*[|\[]\s*Archive of Our Own\]?\s*$", "", _text(soup.title))
    return title or "AO3 works", total


def looks_like_listing(soup: BeautifulSoup) -> bool:
    """Is this a page of blurbs (as opposed to a work, or something else)?"""
    if soup.find(id="workskin") is not None or soup.find(id="preface") is not None:
        return False
    return any(_is_blurb(li) for li in soup.find_all("li", class_="blurb"))


def parse_listing(html: str | bytes | BeautifulSoup, url: str = "") -> ListingPage:
    """Read one page of a listing.

    Raises :class:`NotAListingError` if the page is not a listing at all; a
    listing that happens to be empty is returned with no blurbs.
    """
    soup = html if isinstance(html, BeautifulSoup) else BeautifulSoup(html, "html.parser")
    title, total = _listing_title(soup, url)
    page = ListingPage(title=title, total=total)

    seen: set[str] = set()
    items = [li for li in soup.find_all("li", class_="blurb") if _is_blurb(li)]
    for li in items:
        blurb = _blurb(li)
        if blurb is None:
            page.skipped += 1
        elif blurb.work_id not in seen:
            seen.add(blurb.work_id)
            page.blurbs.append(blurb)

    if not items:
        low_title = _text(soup.title).lower()
        if soup.find(id="loginform") is not None or low_title.startswith("log in"):
            raise RestrictedWorkError(
                "AO3 only shows this page to logged-in users. Open it in your browser, save the "
                "page (Ctrl+S) and import that file here.")
        if soup.find(["ol", "ul"], class_="index") is None:
            raise NotAListingError("This AO3 page does not list any works.")

    for a in soup.find_all("a", rel="next"):
        href = a.get("href")
        target = urljoin(url or f"https://{AO3_HOST}/", href) if href else ""
        if target and _on_ao3(target):
            page.next_url = target
            break
    return page


# ---------------------------------------------------------------------------
# reading a whole listing
# ---------------------------------------------------------------------------

def build_catalog(url: str, fetcher, max_pages: int = DEFAULT_PAGES,
                  on_status: Optional[StatusCallback] = None,
                  on_progress: Optional[ProgressCallback] = None) -> Catalog:
    """Fetch up to ``max_pages`` pages of the listing at ``url``.

    ``fetcher`` is an :class:`pspjournal.fetch.Fetcher`: it spaces the requests
    out and backs off when AO3 is busy.
    """
    say = on_status or (lambda msg: None)
    source = listing_url(url)
    if source is None:
        raise NotAListingError("Not an AO3 page that lists works.")
    max_pages = max(1, min(int(max_pages), MAX_PAGES))

    catalog = Catalog(name="", source=source)
    seen: set[str] = set()
    visited: set[str] = set()
    next_url = source
    while next_url and next_url not in visited and catalog.pages < max_pages:
        visited.add(next_url)
        number = catalog.pages + 1
        say(f"Reading page {number} of {catalog.name or 'the listing'}...")
        html, final_url = fetcher.get_listing_html(next_url)
        page = parse_listing(html, final_url)
        if number == 1:
            catalog.name, catalog.total = page.title, page.total
        for blurb in page.blurbs:
            if blurb.work_id not in seen:
                seen.add(blurb.work_id)
                catalog.blurbs.append(blurb)
        catalog.pages = number
        catalog.skipped += page.skipped
        next_url = page.next_url
        if on_progress:
            expected = max_pages if next_url else number
            if catalog.total:
                expected = min(expected, -(-catalog.total // WORKS_PER_PAGE))
            on_progress(number, max(expected, number))
    catalog.complete = not next_url
    return catalog


# ---------------------------------------------------------------------------
# writing
# ---------------------------------------------------------------------------

def _one_line(text: str) -> str:
    return _SPACES.sub(" ", text).strip()


def _heading(text: str, level: int, align: str = "l") -> Block:
    return Block("text", BlockStyle(heading=level, align=align), [[(text, Inline())]])


def _status(blurb: Blurb) -> str:
    if blurb.complete is None:
        return ""
    return "Complete" if blurb.complete else "Work in Progress"


def _chapters(blurb: Blurb) -> str:
    """'3/3' -> '3 chapters'; an unfinished '7/?' or '30/45' is shown as it is."""
    posted, _, planned = blurb.chapters.partition("/")
    if not posted:
        return ""
    if posted == planned and posted.isdigit():
        return f"{posted} chapter{'' if posted == '1' else 's'}"
    return f"{blurb.chapters} chapters"


class _Writer:
    def __init__(self, ascii_punctuation: bool) -> None:
        self.norm = Normalizer(ascii_punctuation=ascii_punctuation)
        self.conv = Converter(normalizer=self.norm)

    def clean(self, text: str) -> str:
        return _one_line(self.norm.clean(text))

    def name(self, catalog: Catalog) -> str:
        return self.clean(catalog.name) or "AO3 works"

    def page(self, blurb: Blurb) -> list[Block]:
        """The work's page, in the reader's markup: what AO3's blurb shows."""
        bold, plain = Inline(bold=True), Inline()
        glance = [self.clean(blurb.fandoms[0]) if blurb.fandoms else "",
                  f"{blurb.words:,} words" if blurb.words else "",
                  _chapters(blurb), _status(blurb)]
        blocks: list[Block] = [
            _heading(self.clean(blurb.title) or "Untitled", 1, "c"),
            Block("text", BlockStyle(align="c"), [[("by " + self.clean(blurb.author), plain)]]),
            Block("text", BlockStyle(align="c", dim=True),
                  [[("  ·  ".join(g for g in glance if g), Inline(small=True))]]),
            Block("hr"),
        ]
        summary = self.conv.convert(blurb.summary, BlockStyle(quote=1))
        if summary:
            blocks += [_heading("Summary", 3)] + summary

        facts: list[list[tuple[str, Inline]]] = []
        for label, value in (
                ("Fandom", ", ".join(blurb.fandoms)), ("Rating", blurb.rating),
                ("Warnings", ", ".join(blurb.warnings)), ("Category", ", ".join(blurb.categories)),
                ("Relationships", ", ".join(blurb.relationships)),
                ("Characters", ", ".join(blurb.characters)), ("Tags", ", ".join(blurb.tags)),
                ("Series", "; ".join(blurb.series)), ("Language", blurb.language),
                ("Updated", blurb.updated)):
            value = self.clean(value)
            if value:
                facts.append([(label + ": ", bold), (value, plain)])
        counts: list[tuple[str, Inline]] = []
        for label, count in (("Kudos", blurb.kudos), ("Bookmarks", blurb.bookmarks),
                             ("Comments", blurb.comments), ("Hits", blurb.hits)):
            if count:
                if counts:
                    counts.append(("    ", plain))
                counts += [(label + ": ", bold), (f"{count:,}", plain)]
        if counts:
            facts.append(counts)
        if facts:
            blocks.append(_heading("Details", 3))
            blocks += [Block("text", BlockStyle(), [fact]) for fact in facts]
        return blocks


def _section(writer: _Writer, blurb: Blurb) -> str:
    """One work's part of a catalog file: its line, its details, its page."""
    fandom = writer.clean(", ".join(blurb.fandoms))
    lines = [
        "{work=%s}" % blurb.work_id,
        f"title: {writer.clean(blurb.title) or 'Untitled'}",
        f"author: {writer.clean(blurb.author)}",
    ]
    if fandom:
        lines.append(f"fandom: {fandom}")
    lines.append(f"words: {blurb.words}")
    if blurb.chapters:
        lines.append(f"chapters: {blurb.chapters}")
    lines += [f"kudos: {blurb.kudos}", "", render_blocks(writer.page(blurb))]
    return "\n".join(lines)


def _file_text(name: str, source: str, total: int, sections: list[str],
               today: Optional[_dt.date]) -> str:
    lines = [f"format: {FORMAT_VERSION}", f"name: {name}"]
    if source:
        lines.append(f"source: {source}")
    lines += [
        f"updated: {(today or _dt.date.today()).isoformat()}",
        f"works: {len(sections)}",
        f"total: {max(total, len(sections))}",
    ]
    for section in sections:
        lines += ["", section]
    return "\n".join(lines) + "\n"


def render_catalog(catalog: Catalog, ascii_punctuation: bool = False,
                   today: Optional[_dt.date] = None) -> str:
    """The text of a catalog file (docs/FORMAT.md, "Catalogs")."""
    writer = _Writer(ascii_punctuation)
    return _file_text(writer.name(catalog), catalog.source, catalog.size,
                      [_section(writer, blurb) for blurb in catalog.blurbs], today)


def _sections_of(path: Path) -> list[tuple[str, str]]:
    """The works of a catalog file, as ``(work id, the text of its part)``."""
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return []
    sections: list[tuple[str, str]] = []
    work_id, lines = "", []
    for line in text.splitlines() + ["{work=0}"]:        # (a last line to close the last work)
        m = _WORK_TAG.match(line)
        if m:
            if work_id:
                sections.append((work_id, "\n".join(lines).strip("\n")))
            work_id, lines = m.group(1), [line]
        elif work_id:
            lines.append(line)
    return sections


def _choose_path(folder: Path, name: str, source: str) -> tuple[Path, bool]:
    """Pick the catalog's file; reuse the one already made from this listing."""
    base = slugify(name, fallback="catalog")
    n = 1
    while True:
        path = folder / (f"{base}.txt" if n == 1 else f"{base}_{n}.txt")
        if not path.exists():
            return path, False
        head = _read_head(path)
        same = head.get("source") == source if source else (
            not head.get("source") and head.get("name") == name)
        if same:
            return path, True
        n += 1


def write_catalog(catalog: Catalog, library_dir: Path, ascii_punctuation: bool = False,
                  today: Optional[_dt.date] = None) -> CatalogResult:
    """Write ``catalog`` into ``<library>/catalog/`` and say where it went."""
    if not catalog.blurbs:
        raise NotAListingError("There are no works on that page, so there is nothing to browse.")
    writer = _Writer(ascii_punctuation)
    name = writer.name(catalog)
    folder = Path(library_dir) / CATALOG_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    path, existed = _choose_path(folder, name, catalog.source)

    new = {blurb.work_id: _section(writer, blurb) for blurb in catalog.blurbs}
    sections = list(new.values())
    if existed and not catalog.source:
        # A page saved from the browser is one page of its listing.  The
        # works of the pages imported before stay (brought up to date if they
        # are on this page too), and this page's new ones go after them.
        old = _sections_of(path)
        kept = {work_id for work_id, _ in old}
        sections = [new.get(work_id, section) for work_id, section in old]
        sections += [section for work_id, section in new.items() if work_id not in kept]
    total = max(catalog.size, len(sections))
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(_file_text(name, catalog.source, total, sections, today))

    result = CatalogResult(path, name, len(sections), total, updated_existing=existed)
    if not catalog.complete:
        have = f"{len(sections)} work{'s' if len(sections) != 1 else ''}"
        if total > len(sections):
            have += f" of {total:,}"
        result.warnings.append(
            f"The listing goes on: this catalog has its first {have}. "
            "Choose a larger catalog size to get more of it." if catalog.source else
            f"The listing goes on: this catalog has {have}. "
            "To add more, save the listing's other pages and import them too.")
    if len(sections) > MAX_WORKS:
        result.warnings.append(f"The PSP lists the first {MAX_WORKS:,} works of a catalog; "
                               f"this one has {len(sections):,}.")
    if catalog.skipped:
        result.warnings.append(
            f"{catalog.skipped} entr{'y was' if catalog.skipped == 1 else 'ies were'} left out: "
            "only works can be downloaded, not series or links to other sites.")
    return result


# ---------------------------------------------------------------------------
# reading catalogs back
# ---------------------------------------------------------------------------

def read_catalog(path: Path) -> tuple[dict[str, str], list[dict[str, str]]]:
    """Read a catalog file the way the PSP reader does.

    Returns the header and one dict per work: its ``key: value`` lines, plus
    ``id`` and ``page`` (the markup of its page).
    """
    head: dict[str, str] = {}
    works: list[dict[str, str]] = []
    current: Optional[dict[str, str]] = None
    in_head = False
    page: list[str] = []

    def close() -> None:
        if current is not None:
            current["page"] = "\n".join(page).strip("\n")

    with open(path, encoding="utf-8-sig", errors="replace") as fh:
        for raw in fh:
            line = raw.rstrip("\r\n")
            m = _WORK_TAG.match(line)
            if m:
                close()
                current = {"id": m.group(1)}
                works.append(current)
                in_head, page = True, []
            elif current is None or in_head:
                if current is not None and not line.strip():
                    in_head = False
                    continue
                key, sep, value = line.partition(": ")
                if sep:
                    (head if current is None else current)[key.strip()] = value.strip()
            else:
                page.append(line)
    close()
    return head, works


# ---- the jobs :func:`pspjournal.pipeline.run_job` hands over ---------------------------------

Keep = Callable[[Callable[[Path], CatalogResult]], CatalogResult]


def _save_catalog(catalog: Catalog, out_root: Path, options: BundleOptions,
                  say: StatusCallback) -> CatalogResult:
    result = write_catalog(catalog, out_root, options.ascii_punctuation)
    say(f"Saved the catalog “{result.name}” ({result.works} works).")
    return result


def run_listing(listing: str, fetcher: Optional[Fetcher], pages: Optional[int],
                options: BundleOptions, say: StatusCallback,
                on_progress: Optional[ProgressCallback], keep: Keep) -> CatalogResult:
    """Read up to ``pages`` pages of the listing and write a catalog.  ``keep``
    writes it where catalogs go: on the PSP, or on the computer if that fails."""
    fetcher = fetcher or Fetcher(on_status=say)
    catalog = build_catalog(listing, fetcher, pages or DEFAULT_PAGES, on_status=say,
                            on_progress=on_progress)
    return keep(lambda root: _save_catalog(catalog, root, options, say))


def run_saved_listing(html: bytes, options: BundleOptions, say: StatusCallback,
                      keep: Keep) -> Optional[CatalogResult]:
    """A listing page saved from the browser makes a catalog, one page long.
    None when the page is no listing."""
    # (the quick look first: a long story is not parsed twice to find out)
    if b"blurb" in html and b'id="workskin"' not in html and b'id="preface"' not in html:
        soup = BeautifulSoup(html, "html.parser")
        if looks_like_listing(soup):
            page = parse_listing(soup)
            catalog = Catalog(page.title, "", page.blurbs, total=page.total, pages=1,
                              skipped=page.skipped, complete=not page.next_url)
            return keep(lambda root: _save_catalog(catalog, root, options, say))
    return None
