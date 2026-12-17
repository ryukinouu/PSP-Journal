"""Understands Archive of Our Own pages.

Two kinds of HTML are accepted and produce the same :class:`Work`:

* a work page from the site (``/works/<id>?view_full_work=true``)
* a file saved with AO3's own **Download -> HTML** button

Nothing here touches the network; see :mod:`pspjournal.fetch` for that.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from bs4 import BeautifulSoup
from bs4.element import Tag

__all__ = [
    "AO3Error", "AdultContentError", "RestrictedWorkError", "WorkNotFoundError",
    "NotAWorkError", "Chapter", "Work", "extract_work_id", "work_url", "parse_work",
]

AO3_HOST = "archiveofourown.org"

_WORK_URL = re.compile(
    r"(?:https?://)?(?:[\w-]+\.)*"
    r"(?:archiveofourown\.(?:org|com|net|gay)|ao3\.org|archive\.transformativeworks\.org)"
    r"/(?:collections/[^/\s]+/)?works/(\d+)",
    re.I,
)
_SERIES_URL = re.compile(r"(?:archiveofourown\.\w+|ao3\.org)/series/\d+", re.I)
_CHAPTER_PREFIX = re.compile(r"^\s*Chapter\s+\d+\s*(?::\s*(.*))?$", re.S)
_SPACES = re.compile(r"\s+")


class AO3Error(Exception):
    """Base class for problems the user should be told about in plain words."""


class AdultContentError(AO3Error):
    """AO3 is asking the visitor to confirm they want to see adult content."""


class RestrictedWorkError(AO3Error):
    """The work is only visible to logged-in AO3 users."""


class WorkNotFoundError(AO3Error):
    """The work does not exist (deleted, hidden, or a wrong link)."""


class NotAWorkError(AO3Error):
    """The HTML is not an AO3 work at all."""


@dataclass
class Chapter:
    number: int
    title: str = ""                     # empty when the author did not name it
    summary: Optional[Tag] = None
    notes: Optional[Tag] = None
    body: Optional[Tag] = None
    end_notes: Optional[Tag] = None


@dataclass
class Work:
    work_id: str = ""
    url: str = ""
    title: str = "Untitled"
    authors: list[str] = field(default_factory=list)
    summary: Optional[Tag] = None
    notes: Optional[Tag] = None
    end_notes: Optional[Tag] = None
    meta: dict[str, str] = field(default_factory=dict)
    chapters: list[Chapter] = field(default_factory=list)
    skin_css: str = ""
    partial: bool = False               # fewer chapters present than AO3 says exist
    # "" for a story from AO3.  For a book read from a file it is the kind of
    # file ("epub", "fb2", "text", "markdown", "html"): see pspjournal.ebook
    source: str = ""

    @property
    def author(self) -> str:
        return ", ".join(self.authors) if self.authors else "Anonymous"


# ---------------------------------------------------------------------------
# links
# ---------------------------------------------------------------------------

def extract_work_id(text: str) -> Optional[str]:
    """Find the work id in a pasted link (or accept a bare number).

    >>> extract_work_id("https://archiveofourown.org/works/61971136/chapters/158469586")
    '61971136'
    """
    text = text.strip()
    m = _WORK_URL.search(text)
    if m:
        return m.group(1)
    if re.fullmatch(r"\d{1,12}", text):
        return text
    return None


def is_series_link(text: str) -> bool:
    return bool(_SERIES_URL.search(text))


def work_url(work_id: str, full: bool = False, adult: bool = False) -> str:
    url = f"https://{AO3_HOST}/works/{work_id}"
    params = []
    if full:
        params.append("view_full_work=true")
    if adult:
        params.append("view_adult=true")
    return url + ("?" + "&".join(params) if params else "")


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _text(el: Optional[Tag]) -> str:
    if el is None:
        return ""
    return _SPACES.sub(" ", el.get_text(" ", strip=True)).strip()


def _join(items: list[str]) -> str:
    return ", ".join(i for i in (s.strip() for s in items) if i)


def _chapter_title(heading: str) -> str:
    """'Chapter 3: The Fall' -> 'The Fall';  'Chapter 3' -> ''."""
    heading = _SPACES.sub(" ", heading).strip()
    m = _CHAPTER_PREFIX.match(heading)
    if m:
        return (m.group(1) or "").strip()
    return heading


def _skin_css(soup: BeautifulSoup) -> str:
    """Collect work-skin CSS: AO3 scopes every skin rule with ``#workskin``."""
    parts = []
    for style in soup.find_all("style"):
        css = style.string or style.get_text()
        if css and "#workskin" in css:
            parts.append(css)
    return "\n".join(parts)


def _has_content(el: Optional[Tag]) -> bool:
    return el is not None and bool(el.get_text(strip=True) or el.find(["img", "hr"]))


def _keep(el: Optional[Tag]) -> Optional[Tag]:
    return el if _has_content(el) else None


# ---------------------------------------------------------------------------
# the site's work page
# ---------------------------------------------------------------------------

_META_CLASSES = {
    "rating": "rating", "warning": "warnings", "category": "categories",
    "fandom": "fandoms", "relationship": "relationships", "character": "characters",
    "freeform": "tags", "language": "language", "series": "series",
    "collections": "collections",
}


def _check_for_interstitial(soup: BeautifulSoup) -> None:
    """Raise a specific error when AO3 served something other than the work."""
    page = _text(soup.find(id="main") or soup.body or soup)
    title = _text(soup.title).lower()
    low = page.lower()
    if "this work could have adult content" in low or "adult content" in low and "proceed" in low:
        raise AdultContentError(
            "AO3 marks this work as adult content and asks readers to confirm before viewing it.")
    if ("only available to registered users" in low or "restricted=true" in str(soup.find("form") or "")
            or soup.find(id="loginform") is not None or title.startswith("log in")):
        raise RestrictedWorkError(
            "This work is only visible to logged-in AO3 users.")
    if "error 404" in low or "404" in title or "we couldn't find the work" in low:
        raise WorkNotFoundError("AO3 has no work at this address (it may have been deleted).")
    if "this work is part of an ongoing challenge" in low or "has been hidden" in low:
        raise WorkNotFoundError("This work is currently hidden on AO3.")


def _parse_site(soup: BeautifulSoup, work: Work) -> None:
    skin = soup.find(id="workskin")
    assert skin is not None

    preface = skin.find("div", class_="preface")
    if preface is not None:
        title = preface.find(class_="title")
        if title is not None:
            work.title = _text(title) or work.title
        byline = preface.find(class_="byline")
        if byline is not None:
            authors = [_text(a) for a in byline.find_all("a", rel="author")]
            work.authors = [a for a in authors if a] or ([_text(byline)] if _text(byline) else [])
        summary = preface.find("div", class_="summary")
        if summary is not None:
            work.summary = _keep(summary.find("blockquote"))
        notes = preface.find("div", class_="notes")
        if notes is not None:
            work.notes = _keep(notes.find("blockquote"))

    end = skin.find(id="work_endnotes")
    if end is not None:
        work.end_notes = _keep(end.find("blockquote"))

    # tags and statistics
    meta = soup.find("dl", class_="work")
    if meta is not None:
        for dd in meta.find_all("dd", recursive=False):
            classes = dd.get("class") or []
            for cls, key in _META_CLASSES.items():
                if cls in classes:
                    items = [_text(a) for a in dd.find_all("a")]
                    work.meta[key] = _join(items) if items and key != "language" else _text(dd)
                    if key == "series":
                        work.meta[key] = _join([_text(s) for s in dd.find_all(class_="position")]) or _text(dd)
                    break
        stats = meta.find("dl", class_="stats")
        if stats is not None:
            for dd in stats.find_all("dd"):
                classes = dd.get("class") or []
                value = _text(dd)
                if "published" in classes:
                    work.meta["published"] = value
                elif "status" in classes:
                    work.meta["updated"] = value
                    label = _text(dd.find_previous_sibling("dt")).lower()
                    if "completed" in label:
                        work.meta["status"] = "Complete"
                elif "words" in classes:
                    work.meta["words"] = value.replace(",", "")
                elif "chapters" in classes:
                    work.meta["chapters"] = value

    # chapters
    container = skin.find(id="chapters")
    if container is None:
        return
    chapter_divs = [d for d in container.find_all("div", class_="chapter", recursive=False)
                    if d.get("id", "").startswith("chapter-") or d.find(class_="userstuff")]
    if chapter_divs:
        for n, div in enumerate(chapter_divs, 1):
            ch = Chapter(number=n)
            heading = div.find(class_="title")
            if heading is not None:
                ch.title = _chapter_title(_text(heading))
            for module in div.find_all("div", class_="module"):
                classes = module.get("class") or []
                quote = module.find("blockquote")
                if "userstuff" in classes:
                    ch.body = module
                elif "summary" in classes:
                    ch.summary = _keep(quote)
                elif "notes" in classes and "end" in classes:
                    ch.end_notes = _keep(quote)
                elif "notes" in classes:
                    ch.notes = _keep(quote)
            if ch.body is None:
                ch.body = div.find("div", class_="userstuff")
            if ch.body is not None:
                work.chapters.append(ch)
    else:
        body = container.find("div", class_="userstuff") or container
        work.chapters.append(Chapter(number=1, body=body))


# ---------------------------------------------------------------------------
# AO3's downloadable HTML
# ---------------------------------------------------------------------------

_DL_LABELS = {
    "rating": "rating", "archive warning": "warnings", "archive warnings": "warnings",
    "category": "categories", "categories": "categories", "fandom": "fandoms",
    "fandoms": "fandoms", "relationship": "relationships", "relationships": "relationships",
    "character": "characters", "characters": "characters", "additional tags": "tags",
    "language": "language", "series": "series", "collections": "collections",
}


def _labelled_quote(container: Optional[Tag], *labels: str) -> Optional[Tag]:
    """Find ``<p>Label</p><blockquote>`` pairs used throughout the download file."""
    if container is None:
        return None
    wanted = {l.lower() for l in labels}
    for p in container.find_all("p"):
        if _text(p).rstrip(":").lower() in wanted:
            nxt = p.find_next_sibling()
            if nxt is not None and nxt.name == "blockquote":
                return _keep(nxt)
    return None


def _parse_download(soup: BeautifulSoup, work: Work) -> None:
    preface = soup.find(id="preface")
    assert preface is not None

    link = preface.find("a", href=_WORK_URL)
    if link is not None:
        work.work_id = extract_work_id(link["href"]) or work.work_id

    title = preface.find("h1")
    if title is not None:
        work.title = _text(title) or work.title
    byline = preface.find(class_="byline")
    if byline is not None:
        authors = [_text(a) for a in byline.find_all("a")]
        text = re.sub(r"^by\s+", "", _text(byline), flags=re.I)
        work.authors = [a for a in authors if a] or ([text] if text else [])

    tags = preface.find("dl")
    if tags is not None:
        for dt in tags.find_all("dt"):
            label = _text(dt).rstrip(":").lower()
            dd = dt.find_next_sibling("dd")
            if dd is None:
                continue
            if label in _DL_LABELS:
                key = _DL_LABELS[label]
                items = [_text(a) for a in dd.find_all("a")]
                work.meta[key] = _join(items) if items and key not in ("language", "series") else _text(dd)
            elif label == "stats":
                stats = _text(dd)
                for name, key in (("Published", "published"), ("Updated", "updated"),
                                  ("Completed", "updated"), ("Words", "words"),
                                  ("Chapters", "chapters")):
                    m = re.search(name + r":\s*([\d,/?-]+)", stats)
                    if m:
                        work.meta[key] = m.group(1).replace(",", "") if key == "words" else m.group(1)
                if "Completed:" in stats:
                    work.meta["status"] = "Complete"

    work.summary = _labelled_quote(preface, "Summary")
    work.notes = _labelled_quote(preface, "Notes")
    afterword = soup.find(id="afterword")
    work.end_notes = _labelled_quote(afterword, "End Notes", "Notes")

    container = soup.find(id="chapters")
    if container is None:
        return
    current: Optional[Chapter] = None
    for child in container.find_all(["div"], recursive=False):
        classes = child.get("class") or []
        heading = child.find(["h2", "h3"], class_="heading") if "meta" in classes else None
        if heading is not None:
            current = Chapter(number=len(work.chapters) + 1,
                              title=_chapter_title(_text(heading)))
            current.summary = _labelled_quote(child, "Chapter Summary", "Summary")
            current.notes = _labelled_quote(child, "Chapter Notes", "Notes")
            work.chapters.append(current)
        elif "userstuff" in classes:
            if current is None or current.body is not None:
                current = Chapter(number=len(work.chapters) + 1)
                work.chapters.append(current)
            current.body = child
        elif "meta" in classes and current is not None:
            current.end_notes = _labelled_quote(child, "Chapter End Notes", "End Notes", "Notes")
    work.chapters = [c for c in work.chapters if c.body is not None]
    if not work.chapters and _has_content(container):
        # very old single-chapter downloads put the text straight in #chapters
        work.chapters.append(Chapter(number=1, body=container))


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------

def parse_work(html: str | bytes, url: str = "") -> Work:
    """Parse a work from either kind of AO3 HTML.

    Raises a subclass of :class:`AO3Error` with a human-readable message if
    the page is an interstitial (adult warning, login wall, 404) or simply not
    an AO3 work.
    """
    soup = BeautifulSoup(html, "html.parser")
    work = Work(url=url, work_id=extract_work_id(url) or "")

    if soup.find(id="workskin") is not None:
        _parse_site(soup, work)
        if not work.work_id:
            m = re.search(r"/downloads/(\d+)/|/works/(\d+)", str(soup.find(id="main") or ""))
            if m:
                work.work_id = m.group(1) or m.group(2)
    elif soup.find(id="preface") is not None and soup.find(id="chapters") is not None:
        _parse_download(soup, work)
    else:
        _check_for_interstitial(soup)
        raise NotAWorkError("This doesn't look like an AO3 work page.")

    if not work.chapters:
        _check_for_interstitial(soup)
        raise NotAWorkError("The page was recognised as AO3, but no story text was found in it.")

    work.skin_css = _skin_css(soup)
    if work.work_id and not work.url:
        work.url = work_url(work.work_id)
    work.meta.setdefault("status", "Work in Progress" if "?" in work.meta.get("chapters", "")
                         or _unfinished(work.meta.get("chapters", "")) else "Complete")

    posted = re.match(r"(\d+)", work.meta.get("chapters", ""))
    if posted and len(work.chapters) < int(posted.group(1)):
        work.partial = True
    return work


def _unfinished(chapters: str) -> bool:
    m = re.fullmatch(r"\s*(\d+)\s*/\s*(\d+)\s*", chapters)
    return bool(m) and int(m.group(1)) < int(m.group(2))
