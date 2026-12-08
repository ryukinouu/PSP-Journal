"""The local story library and getting stories onto a PSP.

A "library" is just a folder of story folders (``output/`` by default).  The
PSP reader looks for the same folders in ``ms0:/PSP/GAME/PSPJournal/books/``,
so sending a story to the PSP is a copy - with two rules:

* ``save.dat`` (the reading position) belongs to the PSP and is never
  overwritten or deleted from the PC side;
* chapter files that no longer exist in the source are removed, so a
  re-downloaded story does not leave stale chapters behind.

Next to ``books/`` the reader keeps two more things (docs/FORMAT.md):

* ``catalog/`` - the catalogs to browse, copied there from the library's own
  ``catalog/`` folder;
* ``requests.txt`` - the works its owner asked for while browsing.  The
  reader writes it; this side reads it, and takes a work off the list once
  the story has been sent.
"""

from __future__ import annotations

import os
import shutil
import string
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from .bundle import read_meta
from .catalog import CATALOG_FOLDER

__all__ = ["Story", "list_stories", "find_memory_sticks", "resolve_books_dir",
           "send_to_psp", "delete_story", "find_eboot", "install_reader",
           "download_reader", "downloaded_reader", "ReaderDownloadError",
           "Request", "read_requests", "write_requests", "remove_request",
           "send_catalog", "send_catalogs", "delete_catalog",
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
    """All stories under ``root``, newest first."""
    root = Path(root)
    if not root.is_dir():
        return []
    stories = []
    for child in root.iterdir():
        if child.is_dir():
            story = load_story(child)
            if story is not None:
                stories.append(story)
    stories.sort(key=lambda s: (s.path / "meta.txt").stat().st_mtime, reverse=True)
    return stories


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


# ---------------------------------------------------------------------------
# copying
# ---------------------------------------------------------------------------

def send_to_psp(story_dir: Path, books_dir: Path,
                progress: Optional[Callable[[int, int], None]] = None) -> Path:
    """Copy one story folder into the reader's books folder.

    If the story was asked for on the PSP (see :func:`read_requests`), that
    request is done with and comes off the list.
    """
    story_dir = Path(story_dir)
    dest = Path(books_dir) / story_dir.name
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


def delete_story(story_dir: Path) -> None:
    """Remove a story folder (only ever a folder that holds a meta.txt)."""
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


def delete_catalog(path: Path, books_dir: Optional[Path] = None) -> None:
    """Remove a catalog file from the library and, if a PSP is connected,
    its copy there (the reader has no way to remove one itself)."""
    path = Path(path)
    if path.suffix.lower() != ".txt" or path.parent.name != CATALOG_FOLDER:
        return                          # only ever a file in a catalog folder
    path.unlink(missing_ok=True)
    if books_dir is not None:
        try:
            (Path(books_dir).parent / CATALOG_FOLDER / path.name).unlink(missing_ok=True)
        except OSError:
            pass                        # the PSP is not plugged in: its copy stays until it is replaced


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
