"""Catalogs go where the stories go: onto the PSP, or, when that cannot be
written, onto the computer until it can (tests/test_psp_library.py has the
stories' side of this)."""

from conftest import FIXTURES

import psp_journal
from pspjournal import library
from pspjournal.bundle import BundleOptions
from pspjournal.library import (CATALOG_FOLDER, Request, list_catalogs, move_catalog, read_requests,
                                resolve_books_dir, survey, write_requests)
from pspjournal.pipeline import CatalogResult, Job, run_job

STORY = FIXTURES / "download.html"              # The Lighthouse Letters, work 4242, two chapters
LISTING = FIXTURES / "listing_tag.html"


def stick(tmp_path):
    """A memory stick with nothing of ours on it yet; returns its books folder."""
    (tmp_path / "stick" / "PSP" / "GAME").mkdir(parents=True)
    return resolve_books_dir(tmp_path / "stick")


def convert(source, root, **more):
    return run_job(Job(source.name, file=source), root, BundleOptions(), **more)


def test_a_catalog_goes_straight_onto_the_psp(tmp_path):
    books, computer = stick(tmp_path), tmp_path / "computer"
    catalog = convert(LISTING, books, catalog_root=books.parent, fallback_root=computer)
    assert isinstance(catalog, CatalogResult) and not catalog.kept_back
    assert catalog.path.parent == books.parent / CATALOG_FOLDER

    assert not computer.exists()                    # nothing is kept on the computer
    shelf = survey(books, [computer])
    assert [info.path for info in shelf.catalogs] == [catalog.path]
    assert shelf.waiting_catalogs == []


def test_a_catalog_that_cannot_be_written_to_the_psp_is_kept_on_the_computer(tmp_path):
    books, computer = resolve_books_dir(tmp_path / "stick"), tmp_path / "computer"
    catalog = convert(LISTING, books, catalog_root=books.parent, fallback_root=computer,
                      still_there=lambda: False)
    assert catalog.kept_back and catalog.path.parent == computer / CATALOG_FOLDER
    shelf = survey(books, [computer])
    assert not shelf.connected and len(shelf.waiting_catalogs) == 1

    # ... and is moved over once the PSP is back
    (tmp_path / "stick" / "PSP" / "GAME").mkdir(parents=True)
    books = resolve_books_dir(tmp_path / "stick")
    books.mkdir(parents=True, exist_ok=True)
    moved = move_catalog(catalog.path, books)
    assert moved == books.parent / CATALOG_FOLDER / catalog.path.name and moved.is_file()
    assert not catalog.path.exists()


def test_a_catalog_from_the_computer_does_not_replace_a_newer_one(tmp_path):
    books, computer = stick(tmp_path), tmp_path / "computer"
    on_psp = convert(LISTING, books, catalog_root=books.parent)
    old = convert(LISTING, computer)
    text = old.path.read_text(encoding="utf-8")
    day = next(line for line in text.split("\n") if line.startswith("updated:"))
    old.path.write_text(text.replace(day, "updated: 2026-01-01"), encoding="utf-8", newline="\n")
    before = on_psp.path.read_bytes()
    assert move_catalog(old.path, books) == on_psp.path
    assert on_psp.path.read_bytes() == before and not old.path.exists()


def test_command_line_writes_a_story_and_a_catalog_to_the_psp_that_is_connected(tmp_path, monkeypatch, capsys):
    books = stick(tmp_path)
    monkeypatch.setattr(library, "find_memory_sticks", lambda: [tmp_path / "stick"])
    monkeypatch.chdir(tmp_path)
    write_requests(books, [Request("4242", "The one that is about to arrive")])

    assert psp_journal.main([str(STORY), str(LISTING)]) == 0
    assert (books / "The_Lighthouse_Letters" / "ch01.txt").is_file()
    assert len(list_catalogs(books.parent)) == 1
    assert read_requests(books) == []
    assert "The PSP is at" in capsys.readouterr().out
    # nothing but the memory stick was written to
    assert sorted(p.name for p in tmp_path.iterdir()) == ["stick"]


def test_pasted_links_to_pages_that_list_works_make_catalogs():
    from pspjournal.pipeline import parse_inputs

    jobs = parse_inputs("https://archiveofourown.org/works/111 https://archiveofourown.org/series/9 banana")
    assert [j.work_id for j in jobs] == ["111", None, None]
    assert jobs[1].listing == "https://archiveofourown.org/series/9" and jobs[1].error is None
    assert "Not an AO3 link to a work, or to a page that lists works" in jobs[2].error
