# Part of PSP-Journal Pro. Copyright (C) 2026 Mahir Hassan. Licensed under GPL-3.0-or-later (see LICENSE).
"""Manga, manhwa, webtoons and comics: a file or a folder as chapters of pictures.

What is read:

    CBZ / ZIP     pictures in a zip; folders inside it are chapters
    a folder      pictures in it are one chapter; its sub-folders and the CBZ
                  files in it are a chapter each

Nothing is ever unpacked to disk: a picture is read from its archive into
memory when its turn comes, and never by a path taken from the archive.

``ComicInfo.xml``, where a file has one, gives the series, the chapter's name,
who made it and whether it reads right to left.  Otherwise the reading is
told from the pictures: far taller than wide is a strip to read downwards
(a webtoon), anything else is pages.

The pictures are made ready for the PSP by :mod:`pspjournal.comicpack`.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Callable, Optional

from pspjournal.ao3 import AO3Error
from pspjournal.ebook import ZIP_ERRORS

__all__ = ["Comic", "ComicChapter", "ComicError", "Page", "PICTURES", "READINGS", "is_comic_folder",
           "natural_key", "open_comic"]

PICTURES = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".avif")
ARCHIVES = (".cbz", ".zip")

#: How a comic is read: a strip downwards, or pages from the right or the left.
READINGS = ("down", "rtl", "ltr")

MAX_PICTURE = 96 * 1024 * 1024      # bytes of one picture file: more is no page of a comic
MAX_PAGES = 20000


class ComicError(AO3Error):
    """A comic could not be read; the message says why in plain words."""


@dataclass
class Page:
    name: str                               # as it is called in its archive or folder
    read: Callable[[], bytes]               # the picture file's bytes


@dataclass
class ComicChapter:
    title: str
    pages: list[Page] = field(default_factory=list)
    number: str = ""                        # "12", "12.5": what ComicInfo.xml calls it


@dataclass
class Comic:
    title: str
    chapters: list[ComicChapter] = field(default_factory=list)
    authors: list[str] = field(default_factory=list)
    summary: str = ""
    reading: str = ""                       # one of READINGS, or "" when nothing says
    source: str = "cbz"                     # "cbz" or "folder"
    series: bool = False                    # the title is a series' name: chapters added
                                            # later belong to the same comic
    _open: list[zipfile.ZipFile] = field(default_factory=list, repr=False)

    @property
    def pages(self) -> int:
        return sum(len(chapter.pages) for chapter in self.chapters)

    def close(self) -> None:
        for archive in self._open:
            archive.close()
        self._open.clear()


def natural_key(name: str) -> list:
    """Sort key that puts "page 2" before "page 10"."""
    return [(0, int(part), "") if part.isdigit() else (1, 0, part.casefold())
            for part in re.split(r"(\d+)", name) if part]


def _is_picture(name: str) -> bool:
    base = name.rsplit("/", 1)[-1]
    return (name.lower().endswith(PICTURES) and not base.startswith(".")
            and "__MACOSX" not in name.split("/"))


def _nice(name: str) -> str:
    """A file's or folder's name as a title: no ending, no underscores."""
    for ending in ARCHIVES:
        if name.lower().endswith(ending):
            name = name[:-len(ending)]
    return re.sub(r"\s+", " ", name.replace("_", " ")).strip() or "Comic"


def is_comic_folder(path: Path) -> bool:
    """Does this folder hold pictures, or folders or CBZ files of them?"""
    try:
        for child in sorted(path.iterdir())[:2000]:
            if child.is_file() and child.name.lower().endswith(PICTURES + ARCHIVES):
                return True
            if child.is_dir() and any(
                    grand.is_file() and grand.name.lower().endswith(PICTURES)
                    for grand in list(child.iterdir())[:200]):
                return True
    except OSError:
        pass
    return False


# ---------------------------------------------------------------------------
# ComicInfo.xml
# ---------------------------------------------------------------------------

@dataclass
class _Info:
    series: str = ""
    title: str = ""
    number: str = ""
    volume: str = ""
    writers: list[str] = field(default_factory=list)
    summary: str = ""
    reading: str = ""


def _one_line(text: Optional[str]) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _comic_info(data: bytes) -> _Info:
    info = _Info()
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return info
    said = {child.tag.rsplit("}", 1)[-1].lower(): (child.text or "") for child in root}
    info.series = _one_line(said.get("series"))
    info.title = _one_line(said.get("title"))
    info.number = _one_line(said.get("number"))
    info.volume = _one_line(said.get("volume"))
    info.summary = (said.get("summary") or "").strip()
    seen: set[str] = set()
    for key in ("writer", "penciller"):
        for name in (said.get(key) or "").split(","):
            name = _one_line(name)
            if name and name.casefold() not in seen:
                seen.add(name.casefold())
                info.writers.append(name)
    manga = _one_line(said.get("manga")).lower()
    if manga == "yesandrighttoleft":
        info.reading = "rtl"
    return info


# ---------------------------------------------------------------------------
# a zip
# ---------------------------------------------------------------------------

def _zip_reader(archive: zipfile.ZipFile, info: zipfile.ZipInfo, shown: str) -> Callable[[], bytes]:
    def read() -> bytes:
        if info.file_size > MAX_PICTURE:
            raise ComicError(f"{shown} holds a picture too large to be a page ({info.filename}).")
        try:
            return archive.read(info)
        except ZIP_ERRORS as exc:
            raise ComicError(f"{shown} is damaged: {info.filename} cannot be read ({exc}).") from exc
    return read


def _open_zip(path: Path, comic: Comic) -> tuple[list[ComicChapter], _Info]:
    """The chapters in one zip (one for each folder in it that holds pictures)."""
    try:
        archive = zipfile.ZipFile(path)
    except ZIP_ERRORS as exc:
        raise ComicError(f"{path.name} is damaged, or not a CBZ file: {exc}") from exc
    comic._open.append(archive)
    info = _Info()
    folders: dict[str, list[zipfile.ZipInfo]] = {}
    for entry in archive.infolist():
        name = entry.filename.replace("\\", "/")
        if entry.is_dir():
            continue
        if name.rsplit("/", 1)[-1].lower() == "comicinfo.xml" and entry.file_size <= 1024 * 1024:
            try:
                info = _comic_info(archive.read(entry))
            except ZIP_ERRORS:
                pass
        elif _is_picture(name):
            folders.setdefault(str(PurePosixPath(name).parent), []).append(entry)
    chapters = []
    for folder in sorted(folders, key=natural_key):
        entries = sorted(folders[folder], key=lambda e: natural_key(e.filename.replace("\\", "/")))
        last = folder.rsplit("/", 1)[-1]
        title = "" if not last.strip(".") else _nice(last)
        chapters.append(ComicChapter(title, [Page(e.filename, _zip_reader(archive, e, path.name))
                                             for e in entries]))
    return chapters, info


# ---------------------------------------------------------------------------
# a folder
# ---------------------------------------------------------------------------

def _file_reader(path: Path) -> Callable[[], bytes]:
    def read() -> bytes:
        try:
            if path.stat().st_size > MAX_PICTURE:
                raise ComicError(f"{path.name} is too large to be a page.")
            return path.read_bytes()
        except OSError as exc:
            raise ComicError(f"Could not read {path.name}: {exc.strerror or exc}") from exc
    return read


def _pictures_in(folder: Path) -> list[Page]:
    try:
        files = [p for p in folder.iterdir() if p.is_file() and _is_picture(p.name)]
    except OSError as exc:
        raise ComicError(f"Could not read {folder.name}: {exc.strerror or exc}") from exc
    return [Page(p.name, _file_reader(p)) for p in sorted(files, key=lambda p: natural_key(p.name))]


def _open_folder(path: Path, comic: Comic) -> _Info:
    info = _Info()
    own = _pictures_in(path)
    if own:
        comic.chapters.append(ComicChapter("", own))
    try:
        children = sorted(path.iterdir(), key=lambda p: natural_key(p.name))
    except OSError as exc:
        raise ComicError(f"Could not read {path.name}: {exc.strerror or exc}") from exc
    for child in children:
        if child.name.startswith(".") or child.name == "__MACOSX":
            continue
        if child.is_dir():
            pages = _pictures_in(child)
            if pages:
                comic.chapters.append(ComicChapter(_nice(child.name), pages))
        elif child.is_file() and child.name.lower().endswith(ARCHIVES):
            chapters, inside = _open_zip(child, comic)
            for chapter in chapters:
                # one chapter in the file: it is called what the file says, or what the file is called
                name = inside.title or _nice(child.name)
                chapter.title = name if len(chapters) == 1 else f"{_nice(child.name)}: {chapter.title}"
                chapter.number = inside.number if len(chapters) == 1 else ""
                comic.chapters.append(chapter)
            info.series = info.series or inside.series
            info.reading = info.reading or inside.reading
            info.writers = info.writers or inside.writers
            info.summary = info.summary or inside.summary
    return info


# ---------------------------------------------------------------------------

def open_comic(path: Path) -> Comic:
    """Read what ``path`` holds: a CBZ file, or a folder of pictures.

    The pictures themselves are read later, one at a time.  Call
    :meth:`Comic.close` when done.  Raises :class:`ComicError`.
    """
    path = Path(path)
    if path.is_dir():
        comic = Comic(title=_nice(path.name), source="folder")
        try:
            info = _open_folder(path, comic)
        except BaseException:
            comic.close()
            raise
        comic.series = True             # a folder is a series: what is added to it later joins it
    else:
        comic = Comic(title=_nice(path.name), source="cbz")
        try:
            comic.chapters, info = _open_zip(path, comic)
        except BaseException:
            comic.close()
            raise
        if info.series:
            # a file that names its series is one part of it: the comic is the
            # series, and this is a chapter (or a volume) of it
            comic.title = info.series
            comic.series = True
            part = info.title or (f"Volume {info.volume}" if info.volume and not info.number else "") \
                or (f"Chapter {info.number}" if info.number else "") or _nice(path.name)
            for chapter in comic.chapters:
                chapter.title = part if len(comic.chapters) == 1 else f"{part}: {chapter.title}"
                chapter.number = info.number if len(comic.chapters) == 1 else ""
        elif len(comic.chapters) == 1 and info.title:
            comic.title = info.title
    comic.authors = info.writers
    comic.summary = info.summary
    comic.reading = info.reading
    comic.chapters = [chapter for chapter in comic.chapters if chapter.pages]
    if not comic.chapters:
        comic.close()
        raise ComicError(f"No pictures were found in {path.name}. A comic is a CBZ file, or a "
                         "folder, of JPEG, PNG or WebP pictures.")
    if comic.pages > MAX_PAGES:
        comic.close()
        raise ComicError(f"{path.name} holds {comic.pages:,} pictures: too many for one comic.")
    return comic
