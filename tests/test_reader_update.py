"""The downloader keeps the reader on the PSP up to date: it tells which
version a reader is, fetches the reader released with its own version, and
replaces the old one without ever leaving the PSP without a working reader."""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

from pspjournal import __version__
from pspjournal.library import (READER_RELEASE_URL, READER_URL, ReaderDownloadError, fetch_reader,
                                install_reader, reader_path, reader_version, resolve_books_dir,
                                survey, version_tuple)

ROOT = Path(__file__).resolve().parents[1]
READER_SRC = ROOT / "psp_reader" / "src"


def _eboot(path: Path, text: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\0PBP" + b"\0" * 64 + text + b"\0" * 64)
    return path


def test_the_reader_carries_the_programs_version():
    # The downloader compares the PSP's reader with its own version, and fetches
    # read-vX.Y.Z for it: so the reader has to be raised together with the program.
    common = (READER_SRC / "common.h").read_text(encoding="utf-8")
    assert re.search(r'#define APP_VERSION\s+"([^"]+)"', common).group(1) == __version__
    assert re.search(r'#define APP_NAME\s+"([^"]+)"', common).group(1) == "PSP-Journal"
    # ... and shows "PSP-Journal X.Y.Z" in its options panel, which is how its version is read
    assert 'APP_NAME " " APP_VERSION' in (READER_SRC / "main.c").read_text(encoding="utf-8")


def test_reader_version(tmp_path):
    new = _eboot(tmp_path / "new" / "EBOOT.PBP", b"PSP-Journal 1.4.1  \xc2\xb7  %ld.%ld MB in use")
    assert reader_version(new) == (1, 4, 1)
    # before the project was renamed
    old = _eboot(tmp_path / "old" / "EBOOT.PBP", b"AO3 Reader 1.0.0")
    assert reader_version(old) == (1, 0, 0)
    # some other program, and no file at all
    assert reader_version(_eboot(tmp_path / "other" / "EBOOT.PBP", b"Some Game 2.0.0")) is None
    assert reader_version(tmp_path / "missing" / "EBOOT.PBP") is None
    # a reader replaced by another version is read again
    _eboot(new, b"PSP-Journal 1.10.0 and a little more")
    os.utime(new, ns=(1, 2_000_000_000))
    assert reader_version(new) == (1, 10, 0)


def test_versions_compare_as_numbers():
    assert version_tuple("1.4.1") == (1, 4, 1)
    assert version_tuple("1.10.0") > version_tuple("1.9.9") > (1, 0, 0)


def test_the_library_says_which_reader_the_psp_has(tmp_path):
    books = resolve_books_dir(tmp_path / "stick")
    books.mkdir(parents=True)
    assert survey(books, []).reader_version is None            # no reader there
    _eboot(reader_path(books), b"PSP-Journal 1.1.0")
    shelf = survey(books, [])
    assert shelf.reader and shelf.reader_version == (1, 1, 0)


def test_fetch_reader_takes_the_release_of_this_version(tmp_path):
    asked = []

    def get(url):
        asked.append(url)
        return b"\0PBP" + url.encode()

    eboot = fetch_reader(tmp_path, "1.4.1", get=get)
    assert asked == [READER_RELEASE_URL.format(version="1.4.1")]
    assert "read-v1.4.1/EBOOT.PBP" in asked[0] and eboot.read_bytes().endswith(asked[0].encode())


def test_fetch_reader_falls_back_to_the_latest_build_for_a_version_not_released(tmp_path):
    asked = []

    def get(url):
        asked.append(url)
        if "read-v" in url:
            raise ReaderDownloadError("the download site answered 404", status=404)
        return b"\0PBPlatest"

    assert fetch_reader(tmp_path, "9.9.9", get=get).read_bytes() == b"\0PBPlatest"
    assert asked == [READER_RELEASE_URL.format(version="9.9.9"), READER_URL]


def test_fetch_reader_does_not_hide_other_failures(tmp_path):
    def offline(url):
        raise ReaderDownloadError("no connection to the download site")

    with pytest.raises(ReaderDownloadError, match="no connection"):
        fetch_reader(tmp_path, "1.4.1", get=offline)


def test_an_update_replaces_the_reader_and_keeps_everything_else(tmp_path):
    books = resolve_books_dir(tmp_path / "stick")
    old = _eboot(reader_path(books), b"PSP-Journal 1.0.0")
    (books.parent / "settings.dat").write_bytes(b"theme")
    (books / "A_Story").mkdir(parents=True)
    (books / "A_Story" / "save.dat").write_bytes(b"page 12")
    new = _eboot(tmp_path / "download" / "EBOOT.PBP", b"PSP-Journal 1.4.1")
    assert install_reader(new, books) == old
    assert reader_version(old) == (1, 4, 1)
    assert (books.parent / "settings.dat").read_bytes() == b"theme"
    assert (books / "A_Story" / "save.dat").read_bytes() == b"page 12"
    assert sorted(p.name for p in books.parent.iterdir()) == ["EBOOT.PBP", "books", "settings.dat"]


def test_a_failed_update_leaves_the_old_reader_working(tmp_path):
    books = resolve_books_dir(tmp_path / "stick")
    old = _eboot(reader_path(books), b"PSP-Journal 1.0.0")
    before = old.read_bytes()
    books.mkdir(parents=True, exist_ok=True)
    with pytest.raises(OSError):
        install_reader(tmp_path / "nowhere" / "EBOOT.PBP", books)
    assert old.read_bytes() == before
    assert not (books.parent / "EBOOT.PBP.part").exists()


def test_an_old_reader_folder_is_updated_where_it_is(tmp_path):
    # a memory stick from the AO3-PSP days keeps its PSP/GAME/AO3Reader folder
    stick = tmp_path / "stick"
    old = _eboot(stick / "PSP" / "GAME" / "AO3Reader" / "EBOOT.PBP", b"AO3 Reader 1.0.0")
    (old.parent / "books").mkdir()
    books = resolve_books_dir(stick)
    assert books.parent.name == "AO3Reader"
    install_reader(_eboot(tmp_path / "new.PBP", b"PSP-Journal 1.4.1"), books)
    assert reader_version(old) == (1, 4, 1)
    assert not (stick / "PSP" / "GAME" / "PSPJournal").exists()
