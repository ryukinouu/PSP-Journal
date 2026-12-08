"""The library on the PSP, and what the downloader does with it.

The library lives on the PSP's memory stick and nowhere else: a folder of
story folders, ``ms0:/PSP/GAME/PSPJournal/books/``.  The downloader writes a
story straight into it, lists what is there, and removes what its owner is
done with; the reader on the PSP can remove a story too.

Stories on the computer are only ever on their way to the PSP: the ones
downloaded before the library moved there, or one that could not be written
because the PSP was unplugged half-way.  Moving one over is a copy and then a
delete - with these rules:

* ``save.dat`` (the reading position) belongs to the PSP and is never
  overwritten by a copy;
* chapter files that no longer exist in the source are removed, so a
  re-downloaded story does not leave stale chapters behind;
* a story never lands on top of a different one that happens to have the
  same folder name, and a copy on the PSP that is newer stays as it is.

Next to ``books/`` the reader keeps two more things (docs/FORMAT.md):

* ``catalog/`` - the catalogs to browse;
* ``requests.txt`` - the works its owner asked for while browsing.  The
  reader writes it; this side reads it, and takes a work off the list once
  the story is on the PSP.
"""

from __future__ import annotations

import os
import shutil
import string
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from .bundle import read_meta
from .catalog import CATALOG_FOLDER, CatalogInfo, list_catalogs

__all__ = ["Story", "list_stories", "Shelf", "survey", "find_memory_sticks", "resolve_books_dir",
           "psp_connected", "reader_installed", "free_space", "find_work",
           "send_to_psp", "move_to_psp", "delete_story", "find_eboot", "install_reader",
           "download_reader", "downloaded_reader", "ReaderDownloadError",
           "Request", "read_requests", "write_requests", "remove_request",
           "send_catalog", "send_catalogs", "move_catalog", "delete_catalog",
           "APP_FOLDER", "OLD_APP_FOLDER", "READER_URL", "REQUESTS_FILE"]

APP_FOLDER = "PSPJournal"
# The reader's folder when the project was AO3-PSP.  A memory stick that has
# one keeps it: the stories, bookmarks and requests in it stay where they are,
# and the reader works from whichever folder its EBOOT.PBP is in.
OLD_APP_FOLDER = "AO3Reader"
SAVE_FILE = "save.dat"
REQUESTS_FILE = "requests.txt"

# The latest reader build, from the public repository that holds the Raven Suite
# downloads (this repository is private, so its own releases cannot be downloaded
# by anyone else).
READER_URL = "https://github.com/ryukinouu/raven-suite-releases/releases/download/read-latest/EBOOT.PBP"
PBP_MAGIC = b"\0PBP"


@dataclass
class Story:
    path: Path
    title: str
    author: str
    chapters: int
    words: int
    work_id: str = ""
    status: str = ""

    @property
    def folder(self) -> str:
        return self.path.name


def _int(value: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def load_story(path: Path) -> Optional[Story]:
    if not (path / "meta.txt").is_file():
        return None
    meta = read_meta(path)
    return Story(
        path=path,
        title=meta.get("title") or path.name,
        author=meta.get("author", ""),
        chapters=_int(meta.get("chapters", "")) or len(list(path.glob("ch*.txt"))),
        words=_int(meta.get("words", "")),
        work_id=meta.get("work_id", ""),
        status=meta.get("status", ""),
    )


def list_stories(root: Path) -> list[Story]:
    """All stories under ``root``, newest first.

    ``root`` may be on a memory stick that is pulled out at any moment: what
    cannot be read is left out, and no folder at all is an empty list.
    """
    root = Path(root)
    found: list[tuple[float, Story]] = []
    try:
        children = list(root.iterdir()) if root.is_dir() else []
    except OSError:
        return []
    for child in children:
        try:
            story = load_story(child) if child.is_dir() else None
            if story is not None:
                found.append(((child / "meta.txt").stat().st_mtime, story))
        except OSError:
            pass
    found.sort(key=lambda item: item[0], reverse=True)
    return [story for _, story in found]


def find_work(books_dir: Path, work_id: str) -> Optional[Path]:
    """The story folder under ``books_dir`` that holds AO3 work ``work_id``."""
    if not work_id:
        return None
    for story in list_stories(books_dir):
        if story.work_id == str(work_id):
            return story.path
    return None


# ---------------------------------------------------------------------------
# finding the PSP
# ---------------------------------------------------------------------------

def _volume_roots() -> list[Path]:
    """Mounted volumes that could be a memory stick."""
    roots: list[Path] = []
    if sys.platform == "win32":
        for letter in string.ascii_uppercase[3:]:          # D: onwards
            root = Path(f"{letter}:\\")
            try:
                if root.exists():
                    roots.append(root)
            except OSError:
                pass
    else:
        user = os.environ.get("USER", "")
        for base in ("/Volumes", f"/media/{user}", f"/run/media/{user}", "/media", "/mnt"):
            p = Path(base)
            if p.is_dir():
                try:
                    roots += [c for c in p.iterdir() if c.is_dir()]
                except OSError:
                    pass
    return roots


def find_memory_sticks() -> list[Path]:
    """Volumes that look like a PSP memory stick (they have ``PSP/GAME``)."""
    sticks = []
    for root in _volume_roots():
        try:
            if (root / "PSP" / "GAME").is_dir():
                sticks.append(root)
        except OSError:
            pass
    return sticks


def _app_dir(game: Path) -> Path:
    """The reader's folder in ``PSP/GAME``: the old one if that is what is there."""
    try:
        if (game / OLD_APP_FOLDER).is_dir() and not (game / APP_FOLDER).exists():
            return game / OLD_APP_FOLDER
    except OSError:
        pass
    return game / APP_FOLDER


def resolve_books_dir(selected: Path) -> Path:
    """Turn whatever folder the user pointed at into the reader's books folder.

    Accepts the memory stick root, its ``PSP`` folder, ``PSP/GAME``, the
    ``PSPJournal`` folder, or the ``books`` folder itself (this also works for
    PPSSPP's ``memstick`` directory).  A stick set up when the project was
    AO3-PSP has an ``AO3Reader`` folder instead, which is used as it is.
    """
    selected = Path(selected)
    name = selected.name.lower()
    app_folders = (APP_FOLDER.lower(), OLD_APP_FOLDER.lower())
    if name == "books" and selected.parent.name.lower() in app_folders:
        return selected
    if name in app_folders:
        return selected / "books"
    if name == "game" and selected.parent.name.lower() == "psp":
        return _app_dir(selected) / "books"
    if name == "psp":
        return _app_dir(selected / "GAME") / "books"
    return _app_dir(selected / "PSP" / "GAME") / "books"


def psp_connected(books_dir: Optional[Path]) -> bool:
    """Is the memory stick (or the folder standing in for one) there right now?

    ``books_dir`` is what :func:`resolve_books_dir` gave: the stick is there
    when its ``PSP/GAME`` folder is.
    """
    if books_dir is None:
        return False
    try:
        return Path(books_dir).parents[1].is_dir()
    except (OSError, IndexError):
        return False


def reader_installed(books_dir: Path) -> bool:
    """Is the reader app in the folder that holds ``books_dir``?"""
    try:
        return (Path(books_dir).parent / "EBOOT.PBP").is_file()
    except OSError:
        return False


def free_space(books_dir: Path) -> Optional[int]:
    """Bytes free on the memory stick, or None if that cannot be told."""
    try:
        return shutil.disk_usage(Path(books_dir).parents[1]).free
    except (OSError, IndexError):
        return None


# ---------------------------------------------------------------------------
# what there is to list
# ---------------------------------------------------------------------------

@dataclass
class Shelf:
    """The library, which is on the PSP - and what an earlier version of this
    program, or an unplugged cable, left on the computer."""
    connected: bool = False
    stories: list[Story] = field(default_factory=list)
    catalogs: list[CatalogInfo] = field(default_factory=list)
    free: Optional[int] = None                      # bytes left on the memory stick
    reader: bool = True                             # the reader app is on it
    waiting_stories: list[Story] = field(default_factory=list)
    waiting_catalogs: list[CatalogInfo] = field(default_factory=list)


def _catalogs(folder: Path) -> list[CatalogInfo]:
    try:
        return list_catalogs(folder)
    except OSError:
        return []                                   # the PSP was pulled out while it was read


def _key(path: Path) -> str:
    return os.path.normcase(os.path.abspath(path))


def survey(books: Optional[Path], folders: list[Path]) -> Shelf:
    """Read what is on the PSP (``books`` is its books folder) and in the
    folders on the computer where stories used to be kept.

    This reads a file per story, from a memory stick: call it on a worker
    thread.  A stick that is pulled out meanwhile is an empty shelf.
    """
    shelf = Shelf(connected=psp_connected(books))
    here: set[str] = set()
    if books is not None and shelf.connected:
        books = Path(books)
        shelf.stories = list_stories(books)
        shelf.catalogs = _catalogs(books.parent)
        shelf.free = free_space(books)
        shelf.reader = reader_installed(books)
        # (somebody may have made the PSP's own folder their library folder)
        here = {_key(books), _key(books.parent)}
    seen: set[str] = set()
    for folder in folders:
        if _key(folder) in here or _key(folder) in seen:
            continue
        seen.add(_key(folder))
        shelf.waiting_stories += list_stories(folder)
        shelf.waiting_catalogs += _catalogs(folder)
    return shelf


# ---------------------------------------------------------------------------
# copying
# ---------------------------------------------------------------------------

def _same_place(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return False


def _destination(story_dir: Path, books_dir: Path) -> Path:
    """Where on the PSP a story from the computer goes.

    Into the folder that already holds the same work, whatever that folder is
    called.  Otherwise into a folder of its own name - unless a different
    story has that name there, which is never written over.
    """
    books_dir = Path(books_dir)
    meta = read_meta(story_dir)
    work_id, title = meta.get("work_id", ""), meta.get("title", "")
    existing = find_work(books_dir, work_id)
    if existing is not None:
        return existing

    def free(dest: Path) -> bool:
        if not dest.exists() or not (dest / "meta.txt").is_file():
            return True                 # nothing there, or what an interrupted copy left
        there = read_meta(dest)
        return not work_id and not there.get("work_id") and there.get("title", "") == title

    names = [story_dir.name] + ([f"{story_dir.name}_{work_id}"] if work_id else [])
    for name in names:
        if free(books_dir / name):
            return books_dir / name
    n = 2
    while not free(books_dir / f"{story_dir.name}_{n}"):
        n += 1
    return books_dir / f"{story_dir.name}_{n}"


def send_to_psp(story_dir: Path, books_dir: Path,
                progress: Optional[Callable[[int, int], None]] = None) -> Path:
    """Copy one story folder into the reader's books folder.

    If the story was asked for on the PSP (see :func:`read_requests`), that
    request is done with and comes off the list.
    """
    story_dir = Path(story_dir)
    dest = _destination(story_dir, books_dir)
    if _same_place(dest, story_dir):
        return dest                     # it is there already: the library folder is the PSP
    dest.mkdir(parents=True, exist_ok=True)

    files = sorted(p for p in story_dir.iterdir() if p.is_file() and p.name != SAVE_FILE)
    wanted = {p.name for p in files}
    for old in dest.iterdir():
        if old.is_file() and old.name not in wanted and old.name != SAVE_FILE:
            old.unlink()
    for i, src in enumerate(files, 1):
        target = dest / src.name
        # skip files that are already identical (memory sticks are slow)
        if not (target.is_file() and target.stat().st_size == src.stat().st_size
                and target.read_bytes() == src.read_bytes()):
            shutil.copyfile(src, target)
        if progress:
            progress(i, len(files))
    try:
        remove_request(books_dir, read_meta(story_dir).get("work_id", ""))
    except OSError:
        pass                            # the story is there; the list is a convenience
    return dest


def _later(a: str, b: str) -> bool:
    """Is the day ``a`` (as written in a file: 2026-12-08) after the day ``b``?"""
    return bool(a and b) and a > b


def move_to_psp(story_dir: Path, books_dir: Path,
                progress: Optional[Callable[[int, int], None]] = None) -> Path:
    """Put a story that is still on the computer on the PSP, and remove it here.

    If the PSP already has the same work and downloaded it on a later day,
    the PSP's copy is the one to keep: nothing is copied over it.  The copy
    on the computer goes either way, once the story is safely on the PSP.
    """
    story_dir = Path(story_dir)
    dest = _destination(story_dir, books_dir)
    if _same_place(dest, story_dir):
        return dest
    newer_there = (dest / "meta.txt").is_file() and _later(
        read_meta(dest).get("downloaded", ""), read_meta(story_dir).get("downloaded", ""))
    if not newer_there:
        dest = send_to_psp(story_dir, books_dir, progress)
    delete_story(story_dir)
    return dest


def delete_story(story_dir: Path) -> None:
    """Remove a story folder, bookmark and all (only ever a folder that holds a meta.txt)."""
    story_dir = Path(story_dir)
    if (story_dir / "meta.txt").is_file():
        shutil.rmtree(story_dir)


def _same_file(a: Path, b: Path) -> bool:
    try:
        return b.is_file() and a.stat().st_size == b.stat().st_size and a.read_bytes() == b.read_bytes()
    except OSError:
        return False


# ---------------------------------------------------------------------------
# catalogs and requests
# ---------------------------------------------------------------------------

def send_catalog(path: Path, books_dir: Path) -> Path:
    """Copy one catalog file next to the PSP's books folder."""
    path = Path(path)
    dest = Path(books_dir).parent / CATALOG_FOLDER
    dest.mkdir(parents=True, exist_ok=True)
    if not _same_file(path, dest / path.name):
        shutil.copyfile(path, dest / path.name)
    return dest / path.name


def send_catalogs(library_dir: Path, books_dir: Path) -> int:
    """Copy all of the library's catalogs to the PSP.

    Returns how many there are on the PSP afterwards that came from here.
    Catalogs already on the PSP that the library does not have are left
    alone: they may have come from another computer.
    """
    source = Path(library_dir) / CATALOG_FOLDER
    files = sorted(source.glob("*.txt")) if source.is_dir() else []
    for src in files:
        send_catalog(src, books_dir)
    return len(files)


def _catalog_day(path: Path) -> str:
    """The ``updated:`` day in a catalog file's first lines, or ""."""
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as fh:
            for _ in range(12):
                key, sep, value = fh.readline().partition(":")
                if sep and key.strip() == "updated":
                    return value.strip()
    except OSError:
        pass
    return ""


def move_catalog(path: Path, books_dir: Path) -> Path:
    """Put a catalog that is still on the computer on the PSP, and remove it here.

    A catalog of the same name that the PSP has from a later day is kept.
    """
    path = Path(path)
    dest = Path(books_dir).parent / CATALOG_FOLDER / path.name
    if _same_place(dest, path):
        return dest
    if not (dest.is_file() and _later(_catalog_day(dest), _catalog_day(path))):
        dest = send_catalog(path, books_dir)
    delete_catalog(path)
    return dest


def delete_catalog(path: Path, books_dir: Optional[Path] = None) -> None:
    """Remove a catalog file: one on the PSP, or one still on the computer.

    With ``books_dir``, a file of the same name next to that books folder
    goes as well.
    """
    path = Path(path)
    if path.suffix.lower() != ".txt" or path.parent.name != CATALOG_FOLDER:
        return                          # only ever a file in a catalog folder
    path.unlink(missing_ok=True)
    if books_dir is not None:
        try:
            (Path(books_dir).parent / CATALOG_FOLDER / path.name).unlink(missing_ok=True)
        except OSError:
            pass                        # the PSP is not plugged in: its copy stays


@dataclass
class Request:
    """A work the PSP's owner asked for in the reader's Browse screen."""
    work_id: str
    title: str = ""

    @property
    def label(self) -> str:
        return self.title or f"work {self.work_id}"


def read_requests(books_dir: Path) -> list[Request]:
    """What the reader wrote to ``requests.txt``: one ``id<TAB>title`` a line."""
    path = Path(books_dir).parent / REQUESTS_FILE
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return []
    requests: list[Request] = []
    seen: set[str] = set()
    for line in text.splitlines():
        work_id, _, title = line.partition("\t")
        work_id = work_id.strip()
        if work_id.isdigit() and int(work_id) > 0 and work_id not in seen:
            seen.add(work_id)
            requests.append(Request(work_id, title.strip()))
    return requests


def write_requests(books_dir: Path, requests: list[Request]) -> None:
    """Replace ``requests.txt``; an empty list removes the file."""
    path = Path(books_dir).parent / REQUESTS_FILE
    if not requests:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        for request in requests:
            fh.write(f"{request.work_id}\t{request.title}\n" if request.title
                     else f"{request.work_id}\n")


def remove_request(books_dir: Path, work_id: str) -> bool:
    """Take one work off the PSP's request list.  True if it was on it."""
    if not work_id:
        return False
    requests = read_requests(books_dir)
    remaining = [r for r in requests if r.work_id != str(work_id)]
    if len(remaining) == len(requests):
        return False
    write_requests(books_dir, remaining)
    return True


def find_eboot(project_root: Path) -> Optional[Path]:
    """Locate a reader (EBOOT.PBP) that was built on this machine."""
    for candidate in (project_root / "dist" / APP_FOLDER / "EBOOT.PBP",
                      project_root / "psp_reader" / "EBOOT.PBP",
                      project_root / "EBOOT.PBP"):
        if candidate.is_file():
            return candidate
    return None


class ReaderDownloadError(Exception):
    """The released reader could not be fetched; the message says why."""


def _http_get(url: str) -> bytes:
    import requests

    from . import __version__

    try:
        response = requests.get(url, headers={"User-Agent": f"PSP-Journal/{__version__}"}, timeout=60)
    except requests.RequestException as exc:
        raise ReaderDownloadError("no connection to the download site") from exc
    if response.status_code != 200:
        raise ReaderDownloadError(f"the download site answered {response.status_code}")
    return response.content


def downloaded_reader(project_root: Path) -> Optional[Path]:
    """The reader fetched by an earlier `download_reader`, if there is one."""
    path = Path(project_root) / "dist" / "latest" / "EBOOT.PBP"
    return path if path.is_file() else None


def download_reader(project_root: Path, get: Callable[[str], bytes] = _http_get,
                    url: str = READER_URL) -> Path:
    """Fetch the latest released reader into ``dist/latest/EBOOT.PBP``.

    For people who have not built the reader themselves.  The previous
    download is only replaced once the new one has arrived whole.
    """
    data = get(url)
    if not data.startswith(PBP_MAGIC):
        raise ReaderDownloadError("what was downloaded is not a PSP program")
    target = Path(project_root) / "dist" / "latest" / "EBOOT.PBP"
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".part")
    try:
        partial.write_bytes(data)
        os.replace(partial, target)
    except OSError as exc:
        raise ReaderDownloadError(exc.strerror or str(exc)) from exc
    return target


def install_reader(eboot: Path, books_dir: Path) -> Path:
    """Copy the reader app next to the books folder (``.../PSPJournal/EBOOT.PBP``)."""
    app_dir = Path(books_dir).parent
    app_dir.mkdir(parents=True, exist_ok=True)
    Path(books_dir).mkdir(exist_ok=True)
    target = app_dir / "EBOOT.PBP"
    shutil.copyfile(eboot, target)
    return target
