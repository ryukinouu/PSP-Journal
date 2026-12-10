"""The library lives on the PSP.

Stories are written straight onto the memory stick, listed and removed
there; what is on the computer is only ever on its way over: the library of
earlier versions, or a story that could not be written because the PSP was
gone.  A folder stands in for the memory stick in all of these.
"""

import pytest

from conftest import FIXTURES, FakeResponse, make_fetcher

import psp_journal
from pspjournal import bundle, library, paths
from pspjournal.ao3 import AO3Error, parse_work
from pspjournal.bundle import BundleOptions, read_meta, write_bundle
from pspjournal.catalog import CATALOG_FOLDER, CatalogResult, list_catalogs
from pspjournal.library import (Request, delete_catalog, delete_story, find_work, free_space,
                                list_stories, move_catalog, move_to_psp, psp_connected,
                                read_requests, reader_installed, resolve_books_dir, send_to_psp,
                                survey, write_requests)
from pspjournal.pipeline import Job, run_job

STORY = FIXTURES / "download.html"              # The Lighthouse Letters, work 4242, two chapters
LONGER = FIXTURES / "site_multichapter.html"    # the same work with three
OTHER = FIXTURES / "site_oneshot.html"          # Tea at Four, work 9001
LISTING = FIXTURES / "listing_tag.html"


def stick(tmp_path):
    """A memory stick with nothing of ours on it yet; returns its books folder."""
    (tmp_path / "stick" / "PSP" / "GAME").mkdir(parents=True)
    return resolve_books_dir(tmp_path / "stick")


def convert(source, root, **more):
    return run_job(Job(source.name, file=source), root, BundleOptions(), **more)


def set_meta(story_dir, key, value):
    """Change one line of a story's meta.txt."""
    path = story_dir / "meta.txt"
    lines = path.read_text(encoding="utf-8").split("\n")
    lines = [f"{key}: {value}" if line.startswith(key + ":") else line for line in lines]
    path.write_text("\n".join(lines), encoding="utf-8", newline="\n")


def titles(stories):
    return sorted(story.title for story in stories)


# -- is it there -------------------------------------------------------------

def test_the_psp_is_connected_when_its_folder_is_there(tmp_path):
    books = resolve_books_dir(tmp_path / "stick")
    assert not psp_connected(None)
    assert not psp_connected(books)                 # no such drive
    (tmp_path / "stick").mkdir()
    assert not psp_connected(books)                 # a drive, but not a PSP's memory stick
    (tmp_path / "stick" / "PSP" / "GAME").mkdir(parents=True)
    assert psp_connected(books)                     # ... even before the reader was ever installed
    assert not reader_installed(books)
    library.install_reader(FIXTURES / "download.html", books)
    assert reader_installed(books)
    assert free_space(books) > 0
    assert free_space(resolve_books_dir(tmp_path / "gone")) is None


def test_listing_a_psp_that_is_not_there_is_an_empty_list(tmp_path):
    books = resolve_books_dir(tmp_path / "gone")
    assert list_stories(books) == []
    assert find_work(books, "4242") is None
    shelf = survey(books, [tmp_path / "nowhere"])
    assert not shelf.connected and shelf.stories == [] and shelf.catalogs == []
    assert shelf.waiting_stories == [] and shelf.free is None
    assert not survey(None, []).connected


# -- downloading -------------------------------------------------------------

def test_a_download_goes_straight_onto_the_psp(tmp_path):
    books, computer = stick(tmp_path), tmp_path / "computer"
    write_requests(books, [Request("4242", "The one that is about to arrive"), Request("7", "Another")])

    story = convert(STORY, books, catalog_root=books.parent, fallback_root=computer,
                    still_there=lambda: psp_connected(books))
    assert story.path == books / "The_Lighthouse_Letters" and not story.kept_back
    assert (story.path / "meta.txt").is_file() and (story.path / "ch02.txt").is_file()

    catalog = convert(LISTING, books, catalog_root=books.parent, fallback_root=computer)
    assert isinstance(catalog, CatalogResult) and not catalog.kept_back
    assert catalog.path.parent == books.parent / CATALOG_FOLDER

    assert not computer.exists()                    # nothing is kept on the computer
    shelf = survey(books, [computer])
    assert shelf.connected and titles(shelf.stories) == ["The Lighthouse Letters"]
    assert [info.path for info in shelf.catalogs] == [catalog.path]
    assert shelf.waiting_stories == [] and shelf.waiting_catalogs == []
    assert find_work(books, "4242") == story.path and find_work(books, "") is None


def test_a_download_again_updates_the_story_on_the_psp_and_keeps_the_bookmark(tmp_path):
    books = stick(tmp_path)
    first = convert(STORY, books)
    (first.path / "save.dat").write_bytes(b"where I was")
    again = convert(LONGER, books)
    assert again.path == first.path and again.updated_existing and again.chapters == 3
    assert (first.path / "save.dat").read_bytes() == b"where I was"
    assert len(list_stories(books)) == 1


def test_a_story_that_cannot_be_written_to_the_psp_is_kept_on_the_computer(tmp_path):
    books, computer = resolve_books_dir(tmp_path / "stick"), tmp_path / "computer"
    # the PSP was pulled out between pressing Download and the story arriving
    story = convert(STORY, books, catalog_root=books.parent, fallback_root=computer,
                    still_there=lambda: psp_connected(books))
    assert story.kept_back == "the PSP is no longer connected"
    assert story.path == computer / "The_Lighthouse_Letters"
    assert not (tmp_path / "stick").exists()        # nothing was made where the PSP used to be
    catalog = convert(LISTING, books, catalog_root=books.parent, fallback_root=computer,
                      still_there=lambda: False)
    assert catalog.kept_back and catalog.path.parent == computer / CATALOG_FOLDER

    shelf = survey(books, [computer])
    assert not shelf.connected and shelf.stories == []
    assert titles(shelf.waiting_stories) == ["The Lighthouse Letters"]
    assert len(shelf.waiting_catalogs) == 1

    # with nowhere else to put it, it is an error with words for the user
    with pytest.raises(AO3Error, match="Could not write"):
        convert(STORY, books, still_there=lambda: False)


def test_a_write_that_fails_half_way_falls_back_and_leaves_no_half_story(tmp_path, monkeypatch):
    books, computer = stick(tmp_path), tmp_path / "computer"
    real_write, written = bundle._write, []

    def full_stick(path, text):
        if books in path.parents:
            written.append(path.name)
            if len(written) > 1:
                raise OSError(28, "No space left on device")
        real_write(path, text)

    monkeypatch.setattr(bundle, "_write", full_stick)
    story = convert(LONGER, books, fallback_root=computer)
    assert written == ["ch01.txt", "ch02.txt"]      # it got as far as the second chapter
    assert story.kept_back == "No space left on device"
    assert story.path == computer / "The_Lighthouse_Letters" and story.chapters == 3
    # half a story would be listed by the reader as a story: the folder is gone again
    assert list(books.iterdir()) == []

    # a story that was there before stays readable: its old chapter list is untouched
    monkeypatch.setattr(bundle, "_write", real_write)
    old = convert(STORY, books)
    (old.path / "save.dat").write_bytes(b"where I was")
    written.clear()
    monkeypatch.setattr(bundle, "_write", full_stick)
    again = convert(LONGER, books, fallback_root=computer)
    assert again.kept_back and read_meta(old.path)["chapters"] == "2"
    assert (old.path / "save.dat").read_bytes() == b"where I was"


# -- what is still on the computer -------------------------------------------

def test_a_library_from_before_is_moved_to_the_psp(tmp_path):
    books, computer = stick(tmp_path), tmp_path / "AO3 Stories"
    one, two = convert(STORY, computer), convert(OTHER, computer)
    catalog = convert(LISTING, computer)
    write_requests(books, [Request("9001", "Tea at Four")])

    shelf = survey(books, [computer, computer])     # (named twice: listed once)
    assert shelf.connected and shelf.stories == []
    assert titles(shelf.waiting_stories) == ["Tea at Four", "The Lighthouse Letters"]
    assert [info.path for info in shelf.waiting_catalogs] == [catalog.path]

    progress = []
    dest = move_to_psp(one.path, books, progress=lambda done, total: progress.append((done, total)))
    assert dest == books / "The_Lighthouse_Letters" and (dest / "meta.txt").is_file()
    assert not one.path.exists() and progress[-1][0] == progress[-1][1]
    assert move_to_psp(two.path, books) == books / "Tea_at_Four"
    assert read_requests(books) == []               # it arrived, so it is no longer asked for
    moved = move_catalog(catalog.path, books)
    assert moved == books.parent / CATALOG_FOLDER / catalog.path.name and moved.is_file()
    assert not catalog.path.exists()

    shelf = survey(books, [computer])
    assert titles(shelf.stories) == ["Tea at Four", "The Lighthouse Letters"]
    assert len(shelf.catalogs) == 1
    assert shelf.waiting_stories == [] and shelf.waiting_catalogs == []


def test_moving_keeps_the_bookmark_and_the_newer_copy(tmp_path):
    books, computer = stick(tmp_path), tmp_path / "computer"
    on_psp = convert(LONGER, books)                 # three chapters, downloaded today
    (on_psp.path / "save.dat").write_bytes(b"where I was")

    # an older download of the same work on the computer does not undo the newer one
    old = convert(STORY, computer)
    set_meta(old.path, "downloaded", "2026-01-01")
    assert move_to_psp(old.path, books) == on_psp.path
    assert not old.path.exists()
    assert read_meta(on_psp.path)["chapters"] == "3"
    assert (on_psp.path / "save.dat").read_bytes() == b"where I was"

    # a newer one replaces what is on the PSP, and the bookmark stays
    set_meta(on_psp.path, "downloaded", "2026-01-01")
    newer = convert(STORY, computer)
    (newer.path / "save.dat").write_bytes(b"junk from the computer")
    assert move_to_psp(newer.path, books) == on_psp.path
    assert read_meta(on_psp.path)["chapters"] == "2" and not (on_psp.path / "ch03.txt").exists()
    assert (on_psp.path / "save.dat").read_bytes() == b"where I was"
    assert not newer.path.exists() and len(list_stories(books)) == 1


def test_a_story_never_lands_on_top_of_a_different_one(tmp_path):
    books, computer = stick(tmp_path), tmp_path / "computer"
    # the same work under another folder name on the PSP: that folder is the one
    there = convert(STORY, books)
    renamed = there.path.with_name("Letters_renamed_by_hand")
    there.path.rename(renamed)
    here = convert(STORY, computer)
    assert send_to_psp(here.path, books) == renamed
    assert [story.path for story in list_stories(books)] == [renamed]

    # another story that happens to have the same folder name is left alone
    impostor = books / "Tea_at_Four"
    impostor.mkdir()
    (impostor / "meta.txt").write_text("format: 1\ntitle: A different tea\nwork_id: 5\n", encoding="utf-8")
    (impostor / "save.dat").write_bytes(b"its own bookmark")
    tea = convert(OTHER, computer)
    dest = send_to_psp(tea.path, books)
    assert dest == books / "Tea_at_Four_9001"
    assert read_meta(impostor)["title"] == "A different tea"
    assert sorted(p.name for p in impostor.iterdir()) == ["meta.txt", "save.dat"]
    assert send_to_psp(tea.path, books) == dest     # and the next time it is found by its work

    # what an interrupted copy left (no meta.txt yet) is finished, not avoided
    shutil_left = books / "Tea_at_Four_9001"
    (shutil_left / "meta.txt").unlink()
    assert send_to_psp(tea.path, books) == shutil_left and (shutil_left / "meta.txt").is_file()


def test_a_library_folder_that_is_the_psp_itself_is_not_moved_onto_itself(tmp_path):
    books = stick(tmp_path)
    story = convert(STORY, books)
    catalog = convert(LISTING, books, catalog_root=books.parent)
    # somebody had made the memory stick's own folders their library folder
    shelf = survey(books, [books, books.parent])
    assert titles(shelf.stories) == ["The Lighthouse Letters"]
    assert shelf.waiting_stories == [] and shelf.waiting_catalogs == []
    # and even if asked to, nothing is deleted
    assert move_to_psp(story.path, books) == story.path and (story.path / "meta.txt").is_file()
    assert move_catalog(catalog.path, books) == catalog.path and catalog.path.is_file()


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


# -- removing ----------------------------------------------------------------

def test_removing_from_the_psp(tmp_path):
    books, computer = stick(tmp_path), tmp_path / "computer"
    story, other = convert(STORY, books), convert(OTHER, books)
    catalog = convert(LISTING, books, catalog_root=books.parent)
    waiting = convert(LISTING, computer)            # the same catalog, still on the computer
    (story.path / "save.dat").write_bytes(b"where I was")

    delete_story(story.path)
    assert not story.path.exists() and titles(list_stories(books)) == ["Tea at Four"]
    delete_story(books)                             # not a story folder: nothing happens
    assert other.path.is_dir()

    # a catalog on the PSP goes without the one on the computer, and the other way round
    delete_catalog(catalog.path)
    assert not catalog.path.exists() and waiting.path.is_file()
    catalog = convert(LISTING, books, catalog_root=books.parent)
    delete_catalog(waiting.path)
    assert not waiting.path.exists() and catalog.path.is_file()
    delete_catalog(other.path / "meta.txt")         # not a catalog: nothing happens
    assert (other.path / "meta.txt").is_file()
    assert [info.path for info in list_catalogs(books.parent)] == [catalog.path]


# -- where stories used to be kept -------------------------------------------

def test_folders_of_earlier_libraries(monkeypatch, tmp_path):
    # from a checkout: the folder a waiting story goes to, and the one that was chosen
    assert paths.computer_libraries() == [paths.CHECKOUT / "output"]
    chosen = tmp_path / "My stories"
    assert paths.computer_libraries(str(chosen)) == [chosen, paths.CHECKOUT / "output"]
    assert paths.computer_libraries(str(paths.CHECKOUT / "output")) == [paths.CHECKOUT / "output"]

    # packaged: Documents, under the name PSP-Journal and the one from the AO3-PSP days
    documents = tmp_path / "Documents"
    monkeypatch.setattr(paths, "FROZEN", True)
    monkeypatch.setattr(paths, "documents_dir", lambda: documents)
    assert paths.computer_libraries() == [documents / "PSP-Journal", documents / "AO3 Stories"]
    (documents / "AO3 Stories").mkdir(parents=True)
    assert paths.computer_libraries() == [documents / "AO3 Stories", documents / "PSP-Journal"]
    assert paths.computer_libraries(str(documents / "AO3 Stories")) \
        == [documents / "AO3 Stories", documents / "PSP-Journal"]

    # a library of the AO3-PSP days is found and offered, wherever it was chosen to be
    books = stick(tmp_path)
    convert(STORY, documents / "AO3 Stories")
    convert(OTHER, chosen)
    shelf = survey(books, paths.computer_libraries(str(chosen)))
    assert titles(shelf.waiting_stories) == ["Tea at Four", "The Lighthouse Letters"]


# -- the command line --------------------------------------------------------

def test_command_line_writes_to_the_psp_that_is_connected(tmp_path, monkeypatch, capsys):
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


def test_command_line_without_a_psp_says_so(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(library, "find_memory_sticks", lambda: [])
    monkeypatch.chdir(tmp_path)
    assert psp_journal.main([str(STORY)]) == 2
    assert "No PSP found" in capsys.readouterr().out
    assert psp_journal.main(["--requests"]) == 2
    assert list(tmp_path.iterdir()) == []


def test_command_line_send_to_names_the_memory_stick(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "find_memory_sticks", lambda: [])
    monkeypatch.chdir(tmp_path)
    assert psp_journal.main([str(STORY), "--send-to", str(tmp_path / "stick")]) == 0
    books = resolve_books_dir(tmp_path / "stick")
    assert titles(list_stories(books)) == ["The Lighthouse Letters"]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["stick"]


def test_command_line_with_a_folder_still_writes_to_the_folder(tmp_path, monkeypatch):
    # -o is for whoever wants the files on the computer; with --send-to they are copied over as well
    monkeypatch.setattr(library, "find_memory_sticks", lambda: [])
    out = tmp_path / "out"
    assert psp_journal.main([str(STORY), "-o", str(out)]) == 0
    assert (out / "The_Lighthouse_Letters" / "meta.txt").is_file() and not (tmp_path / "stick").exists()
    assert psp_journal.main([str(OTHER), "-o", str(out), "--send-to", str(tmp_path / "stick")]) == 0
    books = resolve_books_dir(tmp_path / "stick")
    assert (out / "Tea_at_Four" / "meta.txt").is_file() and (books / "Tea_at_Four" / "meta.txt").is_file()


def test_command_line_requests_are_fetched_onto_the_psp(tmp_path, monkeypatch, fixture_html):
    from pspjournal import fetch

    books = stick(tmp_path)
    monkeypatch.setattr(library, "find_memory_sticks", lambda: [tmp_path / "stick"])
    monkeypatch.chdir(tmp_path)
    write_requests(books, [Request("4242", "The Lighthouse Letters")])
    fetcher, _, _ = make_fetcher([FakeResponse(200, fixture_html("site_multichapter.html"))])
    monkeypatch.setattr(fetch, "Fetcher", lambda **kwargs: fetcher)

    assert psp_journal.main(["--requests"]) == 0
    assert read_meta(books / "The_Lighthouse_Letters")["chapters"] == "3"
    assert read_requests(books) == []
    assert fetcher.session.calls == ["https://archiveofourown.org/works/4242?view_full_work=true"]


def test_write_bundle_alone_still_makes_a_folder_anywhere(tmp_path, fixture_html):
    # the format has not changed: a story folder is a story folder wherever it is written
    result = write_bundle(parse_work(fixture_html("site_oneshot.html")), tmp_path / "anywhere")
    assert sorted(p.name for p in result.path.iterdir()) == ["about.txt", "ch01.txt", "meta.txt"]
    assert not result.kept_back
