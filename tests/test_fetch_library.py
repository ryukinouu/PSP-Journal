import pytest

from conftest import FakeResponse, make_fetcher

from pspjournal import edition
from pspjournal.ao3 import AdultContentError, RestrictedWorkError, WorkNotFoundError, parse_work
from pspjournal.bundle import BundleOptions, write_bundle
from pspjournal.fetch import BlockedError, BusyError, CancelledError
from pspjournal.library import (ReaderDownloadError, delete_story, download_reader, downloaded_reader,
                            find_eboot, install_reader, list_stories,
                            resolve_books_dir, send_to_psp)
from pspjournal.pipeline import Job, parse_inputs, run_job


def test_fetcher_identifies_itself_as_a_bot():
    fetcher, _, _ = make_fetcher([])
    assert "bot" in fetcher.session.headers["User-Agent"].lower()


def test_fetch_success_requests_the_full_work_once():
    fetcher, _, _ = make_fetcher([FakeResponse(200, '<div id="workskin">ok</div>')])
    html, url = fetcher.get_work_html("123")
    assert "workskin" in html and url == "https://archiveofourown.org/works/123"
    assert fetcher.session.calls == ["https://archiveofourown.org/works/123?view_full_work=true"]


def test_adult_flag_is_only_sent_with_consent():
    fetcher, _, _ = make_fetcher([FakeResponse(200, '<div id="workskin"></div>')])
    fetcher.get_work_html("123", allow_adult=True)
    assert fetcher.session.calls[0].endswith("view_full_work=true&view_adult=true")


def test_429_is_retried_with_backoff_then_succeeds():
    fetcher, clock, messages = make_fetcher(
        [FakeResponse(429), FakeResponse(503), FakeResponse(200, '<div id="workskin"></div>')])
    fetcher.get_work_html("1")
    assert len(fetcher.session.calls) == 3
    assert clock.now >= 20 + 40 * 0.8                    # two growing waits
    assert any("Retrying in" in m for m in messages)


def test_retry_after_header_is_honoured():
    fetcher, clock, _ = make_fetcher(
        [FakeResponse(429, headers={"Retry-After": "7"}), FakeResponse(200, '<div id="workskin"></div>')])
    fetcher.get_work_html("1")
    assert 8 <= clock.now < 12


def test_gives_up_politely_when_ao3_stays_busy():
    fetcher, _, _ = make_fetcher([FakeResponse(429)] * 3, max_attempts=3)
    with pytest.raises(BusyError) as err:
        fetcher.get_work_html("1")
    assert "Download" in str(err.value) and len(fetcher.session.calls) == 3


def test_requests_are_spaced_out():
    ok = '<div id="workskin"></div>'
    fetcher, clock, _ = make_fetcher([FakeResponse(200, ok), FakeResponse(200, ok)], min_interval=5)
    fetcher.get_work_html("1")
    fetcher.get_work_html("2")
    assert clock.now >= 5


def test_error_statuses_map_to_clear_errors():
    with pytest.raises(WorkNotFoundError):
        make_fetcher([FakeResponse(404)])[0].get_work_html("1")
    with pytest.raises(BlockedError):
        make_fetcher([FakeResponse(403)])[0].get_work_html("1")
    with pytest.raises(RestrictedWorkError):
        make_fetcher([FakeResponse(200, "login", url="https://archiveofourown.org/users/login?restricted=true")]
                     )[0].get_work_html("1")
    with pytest.raises(AdultContentError):
        make_fetcher([FakeResponse(200, "<p>This work could have adult content.</p>")])[0].get_work_html("1")


def test_cancel_interrupts_a_wait():
    fetcher, _, _ = make_fetcher([FakeResponse(429), FakeResponse(200, "x")])
    fetcher.cancel.set()
    with pytest.raises(CancelledError):
        fetcher.get_work_html("1")


# -- pipeline ----------------------------------------------------------------

def test_parse_inputs(monkeypatch):
    monkeypatch.setattr(edition, "PRO", False)
    jobs = parse_inputs("""
        https://archiveofourown.org/works/111/chapters/5
        https://archiveofourown.org/works/111   222
        https://archiveofourown.org/series/9
        banana
    """)
    assert [j.work_id for j in jobs] == ["111", "222", None, None]
    # a series is a page that lists works: the Pro version makes a catalog of it
    assert jobs[2].listing is None and "come with Raven Suite Pro" in jobs[2].error
    assert jobs[3].error == "Not an AO3 link to a work."


def test_run_job_from_a_saved_file(tmp_path):
    from conftest import FIXTURES
    messages = []
    result = run_job(Job("file", file=FIXTURES / "download.html"), tmp_path, BundleOptions(),
                     on_status=messages.append)
    assert (result.path / "ch02.txt").is_file()
    assert messages[-1].startswith("Saved")


def test_run_job_over_the_network(tmp_path, fixture_html):
    fetcher, _, _ = make_fetcher([FakeResponse(200, fixture_html("site_multichapter.html"))])
    result = run_job(Job("w", work_id="4242"), tmp_path, BundleOptions(), fetcher=fetcher)
    assert result.chapters == 3


# -- library -----------------------------------------------------------------

def test_resolve_books_dir(tmp_path):
    want = tmp_path / "PSP" / "GAME" / "PSPJournal" / "books"
    for start in (tmp_path, tmp_path / "PSP", tmp_path / "PSP" / "GAME",
                  tmp_path / "PSP" / "GAME" / "PSPJournal", want):
        assert resolve_books_dir(start) == want


def test_a_stick_from_before_the_rename_keeps_its_folder(tmp_path):
    # the project was AO3-PSP, and its folder on the stick AO3Reader: stories and the
    # places kept in them are there, so that folder goes on being used
    game = tmp_path / "PSP" / "GAME"
    old = game / "AO3Reader" / "books"
    old.mkdir(parents=True)
    for start in (tmp_path, tmp_path / "PSP", game, game / "AO3Reader", old):
        assert resolve_books_dir(start) == old
    # the reader is installed where the stories are
    eboot = tmp_path / "EBOOT.PBP"
    eboot.write_bytes(b"\0PBP")
    assert install_reader(eboot, resolve_books_dir(tmp_path)) == game / "AO3Reader" / "EBOOT.PBP"
    # once there is a folder under the new name, that is the one
    new = game / "PSPJournal" / "books"
    new.mkdir(parents=True)
    for start in (tmp_path, tmp_path / "PSP", game, game / "PSPJournal", new):
        assert resolve_books_dir(start) == new
    assert resolve_books_dir(game / "AO3Reader") == old         # still, when pointed at


def test_library_listing_and_send(fixture_html, tmp_path):
    lib, stick = tmp_path / "output", tmp_path / "stick"
    result = write_bundle(parse_work(fixture_html("site_multichapter.html")), lib)
    (lib / "not_a_story").mkdir()

    stories = list_stories(lib)
    assert [(s.title, s.author, s.chapters) for s in stories] == [("The Lighthouse Letters", "Wren_Hollow", 3)]

    books = resolve_books_dir(stick)
    dest = send_to_psp(result.path, books)
    assert dest == books / "The_Lighthouse_Letters"
    assert sorted(p.name for p in dest.iterdir()) == sorted(p.name for p in result.path.iterdir())

    # the PSP's reading position survives a re-send; stale chapters do not
    (dest / "save.dat").write_bytes(b"psp progress")
    (dest / "ch07.txt").write_text("stale", encoding="utf-8")
    (result.path / "save.dat").write_bytes(b"pc side junk")
    send_to_psp(result.path, books)
    assert (dest / "save.dat").read_bytes() == b"psp progress"
    assert not (dest / "ch07.txt").exists()


def test_delete_story_only_removes_story_folders(fixture_html, tmp_path):
    result = write_bundle(parse_work(fixture_html("site_oneshot.html")), tmp_path / "lib")
    other = tmp_path / "lib" / "keep_me"
    other.mkdir()
    (other / "file.txt").write_text("x", encoding="utf-8")
    delete_story(other)
    delete_story(result.path)
    assert other.exists() and not result.path.exists()


def test_install_reader(tmp_path):
    assert find_eboot(tmp_path) is None
    (tmp_path / "psp_reader").mkdir()
    eboot = tmp_path / "psp_reader" / "EBOOT.PBP"
    eboot.write_bytes(b"\0PBP")
    assert find_eboot(tmp_path) == eboot
    books = resolve_books_dir(tmp_path / "stick")
    target = install_reader(eboot, books)
    assert target == books.parent / "EBOOT.PBP" and target.read_bytes() == b"\0PBP" and books.is_dir()


def test_download_reader(tmp_path):
    assert downloaded_reader(tmp_path) is None
    asked = []

    def get(url):
        asked.append(url)
        return b"\0PBP" + b"reader"

    eboot = download_reader(tmp_path, get=get, url="https://example.invalid/EBOOT.PBP")
    assert asked == ["https://example.invalid/EBOOT.PBP"]
    assert eboot == downloaded_reader(tmp_path) and eboot.read_bytes() == b"\0PBPreader"
    # a download is not a local build: building the reader takes precedence
    assert find_eboot(tmp_path) is None

    # an error page instead of the program: refused, and the earlier download stays
    with pytest.raises(ReaderDownloadError):
        download_reader(tmp_path, get=lambda url: b"<html>Not Found</html>")
    assert eboot.read_bytes() == b"\0PBPreader"
    assert [p.name for p in eboot.parent.iterdir()] == ["EBOOT.PBP"]

    def offline(url):
        raise ReaderDownloadError("no connection to the download site")

    with pytest.raises(ReaderDownloadError, match="no connection"):
        download_reader(tmp_path, get=offline)
