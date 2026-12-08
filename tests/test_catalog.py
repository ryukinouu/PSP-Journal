import datetime
import re

import pytest

from conftest import FIXTURES, ROOT, FakeResponse, make_fetcher

from pspjournal.ao3 import AO3Error, RestrictedWorkError
from pspjournal.bundle import BundleOptions, read_meta
from pspjournal.catalog import (CATALOG_FOLDER, Catalog, CatalogResult, NotAListingError, build_catalog,
                            describe_listing, list_catalogs, listing_url, parse_listing,
                            read_catalog, render_catalog, write_catalog)
from pspjournal.fetch import BlockedError
from pspjournal.library import (Request, delete_catalog, read_requests, remove_request,
                            resolve_books_dir, send_catalog, send_catalogs, send_to_psp,
                            write_requests)
from pspjournal.pipeline import Job, parse_inputs, run_job

TAG_URL = "https://archiveofourown.org/tags/Lighthouses/works"
DAY = datetime.date(2026, 12, 3)


def one_work_page(work_id, title, next_href=""):
    """A minimal listing page with a single blurb."""
    nav = f'<ol class="pagination"><li class="next"><a rel="next" href="{next_href}">Next</a></li></ol>' \
        if next_href else ""
    return f"""<html><head><title>T - Works | Archive of Our Own</title></head><body><div id="main">
      <h2 class="heading">1 - 20 of 41 Works in <a class="tag" href="/tags/T">Tides</a></h2>{nav}
      <ol class="work index group"><li id="work_{work_id}" class="work blurb group">
        <div class="header module"><h4 class="heading"><a href="/works/{work_id}">{title}</a> by
          <a rel="author" href="/users/a/pseuds/a">a</a></h4></div>
        <dl class="stats"><dd class="words">10</dd><dd class="chapters">1/1</dd></dl>
      </li></ol></div></body></html>"""


# -- links -------------------------------------------------------------------

def test_listing_links_are_recognised():
    base = "https://archiveofourown.org"
    assert listing_url("archiveofourown.org/tags/Fluff/works?page=3") == base + "/tags/Fluff/works"
    # the page of a tag, a person or a collection stands for its works
    assert listing_url(base + "/tags/Hurt*s*Comfort") == base + "/tags/Hurt*s*Comfort/works"
    assert listing_url(base + "/users/someone") == base + "/users/someone/works"
    assert listing_url(base + "/users/someone/pseuds/other/bookmarks") \
        == base + "/users/someone/pseuds/other/bookmarks"
    assert listing_url(base + "/collections/Yuletide") == base + "/collections/Yuletide/works"
    assert listing_url("https://ao3.org/series/123") == base + "/series/123"
    # filters and sorting are part of what the listing is; the page number is not
    filtered = listing_url(base + "/works?work_search%5Bsort_column%5D=kudos_count"
                                  "&work_search%5Bquery%5D=&tag_id=Fluff&page=2")
    assert filtered == base + "/works?work_search%5Bsort_column%5D=kudos_count&tag_id=Fluff"
    assert describe_listing(filtered) == "works (filtered)"
    assert describe_listing(base + "/tags/Hurt*s*Comfort/works") == "tags/Hurt/Comfort/works"

    for other in (base + "/works/123", base + "/", base + "/users/a/series", base + "/tags",
                  "https://example.com/tags/x/works", "banana", base + "/series/abc"):
        assert listing_url(other) is None, other


def test_parse_inputs_tells_works_from_listings():
    jobs = parse_inputs("""
        https://archiveofourown.org/works/111/chapters/5
        https://archiveofourown.org/tags/Lighthouses/works?page=2
        https://archiveofourown.org/tags/Lighthouses/works
        https://archiveofourown.org/series/9
        https://archiveofourown.org/collections/Tides/works/222
        banana
    """)
    assert [(j.work_id, j.listing) for j in jobs[:4]] == [
        ("111", None), (None, TAG_URL), (None, "https://archiveofourown.org/series/9"), ("222", None)]
    assert jobs[1].label == "catalog of tags/Lighthouses/works"
    assert jobs[4].error and "AO3" in jobs[4].error and len(jobs) == 5


# -- reading listing pages ---------------------------------------------------

def test_parse_a_tag_listing(fixture_html):
    page = parse_listing(fixture_html("listing_tag.html"), TAG_URL + "?page=1")
    assert page.title == "Works in Lighthouses" and page.total == 47
    assert page.next_url == TAG_URL + "?page=2"
    assert page.skipped == 1                                    # the unrevealed "Mystery Work"
    assert [b.work_id for b in page.blurbs] == [str(4000000000 + n) for n in range(1, 6)]

    first, second, third, fourth, fifth = page.blurbs
    assert (first.title, first.author) == ("The Keeper of Harrow Point", "PSP-Journal sample")
    assert (first.words, first.chapters, first.kudos, first.hits) == (1018, "3/3", 128, 1932)
    assert (first.rating, first.complete, first.updated) == ("General Audiences", True, "2026-12-02")
    assert first.tags == ["Lighthouses", "Text Messages", "Epistolary"]
    assert first.characters == ["Original Characters"] and first.language == "English"

    assert second.authors == ["Wren_Hollow", "Tamsin Reed"] and second.complete is False
    assert second.chapters == "7/?" and second.series == ["Part 2 of The Tidewater Letters"]
    assert second.relationships == ["Odile Verrin/Maren Aske", "Odile Verrin & The Lamp"]
    assert second.categories == ["F/F"] and len(second.summary.find_all("p")) == 4

    assert third.author == "Anonymous" and third.summary is None and third.kudos == 0
    assert third.warnings == ["Creator Chose Not To Use Archive Warnings"]

    # "for saltmarsh" is who it was a gift for, not a second author
    assert fourth.authors == ["marrowlight"] and fourth.fandoms == ["Original Work", "Folklore"]
    assert fourth.warnings == ["Graphic Depictions Of Violence", "Major Character Death"]
    assert fourth.categories == ["F/F", "Gen"]

    # a work shown inside a collection is still that work
    assert fifth.work_id == "4000000005" and fifth.chapters == "30/45" and fifth.complete is False


def test_parse_a_bookmarks_listing(fixture_html):
    page = parse_listing(fixture_html("listing_bookmarks.html"))
    assert page.title == "Bookmarks by harrow_reader" and page.total == 4 and page.next_url == ""
    # a bookmarked series and a link to another site are not works
    assert [b.title for b in page.blurbs] == ["What the Fog Kept", "A Field Guide to Tides"]
    assert page.skipped == 2
    fog = page.blurbs[0]
    # the bookmarker's own tags, notes and date are not the work's
    assert fog.tags == ["Lighthouses", "Ghost Story", "Horror", "Unreliable Narrator"]
    assert fog.updated == "2026-10-09" and "one sitting" not in fog.summary.get_text()


def test_pages_that_are_not_listings(fixture_html):
    with pytest.raises(NotAListingError):
        parse_listing(fixture_html("site_oneshot.html"))
    with pytest.raises(NotAListingError):
        parse_listing("<html><body><p>Hello</p></body></html>")
    with pytest.raises(RestrictedWorkError):
        parse_listing('<html><head><title>Log In | Archive of Our Own</title></head><body>'
                      '<form id="loginform"></form></body></html>')
    # a listing with nothing in it is still a listing
    empty = parse_listing('<div id="main"><h2 class="heading">0 Works in Nothing</h2>'
                          '<ol class="work index group"></ol></div>')
    assert empty.blurbs == [] and empty.title == "Works in Nothing"


def test_search_and_series_pages_get_a_name():
    blurb = ('<li class="work blurb group"><div class="header module"><h4 class="heading">'
             '<a href="/works/5">T</a></h4></div></li>')
    search = parse_listing(
        f'<div id="main"><h2 class="heading">Search Results</h2><h3 class="heading">1,203 Found</h3>'
        f'<ol class="work index group">{blurb}</ol></div>',
        "https://archiveofourown.org/works/search?work_search%5Bquery%5D=lighthouse+keeper")
    assert (search.title, search.total) == ("Search: lighthouse keeper", 1203)
    series = parse_listing(
        f'<div id="main"><h2 class="heading">The Tidewater Letters</h2>'
        f'<ul class="series work index group">{blurb}</ul></div>',
        "https://archiveofourown.org/series/4001")
    assert series.title == "Series: The Tidewater Letters"


# -- reading a whole listing -------------------------------------------------

def test_build_catalog_reads_only_as_many_pages_as_asked():
    pages = [FakeResponse(200, one_work_page(1, "One", "/tags/T/works?page=2")),
             FakeResponse(200, one_work_page(2, "Two", "/tags/T/works?page=3")),
             FakeResponse(200, one_work_page(3, "Three"))]
    fetcher, clock, messages = make_fetcher(pages)
    progress = []
    catalog = build_catalog("https://archiveofourown.org/tags/T/works?page=7", fetcher, max_pages=2,
                            on_status=messages.append, on_progress=lambda i, n: progress.append((i, n)))
    assert fetcher.session.calls == ["https://archiveofourown.org/tags/T/works",
                                     "https://archiveofourown.org/tags/T/works?page=2"]
    assert clock.now >= 5                                       # one request, a pause, the next
    assert [b.title for b in catalog.blurbs] == ["One", "Two"]
    assert (catalog.name, catalog.pages, catalog.complete) == ("Works in Tides", 2, False)
    assert catalog.size == 41 and progress == [(1, 2), (2, 2)]
    assert any("page 2 of Works in Tides" in m for m in messages)


def test_build_catalog_stops_where_the_listing_ends():
    pages = [FakeResponse(200, one_work_page(1, "One", "/tags/T/works?page=2")),
             FakeResponse(200, one_work_page(2, "Two"))]
    fetcher, _, _ = make_fetcher(pages)
    catalog = build_catalog("https://archiveofourown.org/tags/T/works", fetcher, max_pages=9)
    assert len(fetcher.session.calls) == 2 and catalog.complete
    assert catalog.size == 2                    # all of it was read: what we have is what there is


def test_build_catalog_never_leaves_the_archive_or_loops():
    elsewhere = FakeResponse(200, one_work_page(1, "One", "https://example.com/tags/T/works?page=2"))
    fetcher, _, _ = make_fetcher([elsewhere])
    assert build_catalog("https://archiveofourown.org/tags/T/works", fetcher).pages == 1
    again = [FakeResponse(200, one_work_page(1, "One", "/tags/T/works")),
             FakeResponse(200, one_work_page(1, "One", "/tags/T/works"))]
    fetcher, _, _ = make_fetcher(again)
    catalog = build_catalog("https://archiveofourown.org/tags/T/works", fetcher)
    assert len(fetcher.session.calls) == 1 and len(catalog.blurbs) == 1


def test_listing_requests_fail_with_advice():
    for response, error in (
            (FakeResponse(404), AO3Error),
            (FakeResponse(403), BlockedError),
            (FakeResponse(200, "login", url="https://archiveofourown.org/users/login"), RestrictedWorkError)):
        fetcher, _, _ = make_fetcher([response])
        with pytest.raises(error):
            build_catalog(TAG_URL, fetcher)
    with pytest.raises(NotAListingError):
        build_catalog("https://archiveofourown.org/works/1", make_fetcher([])[0])


# -- the catalog file --------------------------------------------------------

def tag_catalog(fixture_html, **kw):
    page = parse_listing(fixture_html("listing_tag.html"), TAG_URL)
    return Catalog(page.title, TAG_URL, page.blurbs, total=page.total, pages=1,
                   skipped=page.skipped, complete=False, **kw)


def test_catalog_file_reads_back_as_written(fixture_html, tmp_path):
    result = write_catalog(tag_catalog(fixture_html), tmp_path, today=DAY)
    assert result.path == tmp_path / CATALOG_FOLDER / "Works_in_Lighthouses.txt"
    assert (result.name, result.works, result.total) == ("Works in Lighthouses", 5, 47)
    assert not result.updated_existing
    assert any("first 5 works of 47" in w for w in result.warnings)
    assert any("1 entry was left out" in w for w in result.warnings)

    raw = result.path.read_bytes()
    assert b"\r" not in raw and not raw.startswith(b"\xef\xbb\xbf")
    head, works = read_catalog(result.path)
    assert head == {"format": "1", "name": "Works in Lighthouses", "source": TAG_URL,
                    "updated": "2026-12-03", "works": "5", "total": "47"}
    assert [w["id"] for w in works] == [str(4000000000 + n) for n in range(1, 6)]

    salt = works[1]
    assert (salt["title"], salt["author"]) == ("Salt and Signal Fires", "Wren_Hollow, Tamsin Reed")
    assert (salt["words"], salt["chapters"], salt["kudos"]) == ("23410", "7/?", "1304")
    assert salt["page"].startswith("{h1}{center}Salt and Signal Fires\n\n{center}by Wren_Hollow, Tamsin Reed")
    assert "23,410 words  ·  7/? chapters  ·  Work in Progress" in salt["page"]
    assert "{quote}The relief keeper arrives" in salt["page"] and "{i}opinions{/i}" in salt["page"]
    assert "{b}Series: {/b}Part 2 of The Tidewater Letters" in salt["page"]
    assert "{b}Kudos: {/b}1,304    {b}Bookmarks: {/b}267" in salt["page"]
    # a brace in a summary is escaped, so no line of a page can pass for a {work=...} line
    assert "long season {{and the weather agrees}." in salt["page"]

    assert "Summary" not in works[2]["page"] and "1 chapter  ·  Complete" in works[2]["page"]
    assert works[3]["fandom"] == "Original Work, Folklore"
    assert "comes in with something in it.\nThe log book says" in works[3]["page"]
    # characters the reader's fonts lack are replaced here, as they are in stories
    assert works[4]["title"] == "Lamplighter’s Almanac ☂ ??"


def test_every_work_line_in_a_catalog_starts_a_work(fixture_html):
    catalog = tag_catalog(fixture_html)
    catalog.blurbs[0].title = "{work=7} is not a tag: here"
    text = render_catalog(catalog, today=DAY)
    assert len(re.findall(r"^\{work=\d+\}$", text, re.M)) == 5
    assert "title: {work=7} is not a tag: here" in text
    assert "{h1}{center}{{work=7} is not a tag: here" in text


def test_rebuilding_a_listing_updates_its_file(fixture_html, tmp_path):
    first = write_catalog(tag_catalog(fixture_html), tmp_path, today=DAY)
    catalog = tag_catalog(fixture_html)
    catalog.blurbs = catalog.blurbs[:2]
    again = write_catalog(catalog, tmp_path, today=DAY)
    assert again.path == first.path and again.updated_existing and again.works == 2

    # another listing that happens to have the same name gets a file of its own
    other = tag_catalog(fixture_html)
    other.source = TAG_URL + "?work_search%5Bcomplete%5D=T"
    assert write_catalog(other, tmp_path, today=DAY).path.name == "Works_in_Lighthouses_2.txt"

    listed = list_catalogs(tmp_path)
    assert [(c.name, c.works, c.total, c.updated) for c in listed] == [
        ("Works in Lighthouses", 2, 47, "2026-12-03"), ("Works in Lighthouses", 5, 47, "2026-12-03")]
    assert list_catalogs(tmp_path / "nowhere") == []

    with pytest.raises(NotAListingError):
        write_catalog(Catalog("Empty", TAG_URL), tmp_path)


def test_the_readers_sample_catalogs_are_what_the_downloader_writes():
    from tools.make_sample_catalogs import SAMPLES, sample_catalogs

    expected = sample_catalogs()
    assert sorted(p.name for p in SAMPLES.glob("*.txt")) == sorted(expected)
    for name, text in expected.items():
        assert (SAMPLES / name).read_text(encoding="utf-8") == text, \
            f"{name} is out of date: run python tools/make_sample_catalogs.py"
    # the sample story is one of the works in them, so the reader can show "On PSP"
    meta = (ROOT / "psp_reader" / "tests" / "sample_story" / "meta.txt").read_text(encoding="utf-8")
    assert "work_id: 4000000001\n" in meta and "{work=4000000001}\n" in expected["Works_in_Lighthouses.txt"]


# -- through the pipeline ----------------------------------------------------

def test_run_job_makes_a_catalog_from_a_listing_link(fixture_html, tmp_path):
    fetcher, _, _ = make_fetcher([FakeResponse(200, fixture_html("listing_tag.html"))])
    messages = []
    result = run_job(Job("catalog", listing=TAG_URL), tmp_path, BundleOptions(), fetcher=fetcher,
                     on_status=messages.append, pages=1)
    assert isinstance(result, CatalogResult) and result.works == 5
    assert result.path.parent == tmp_path / CATALOG_FOLDER
    assert messages[-1] == "Saved the catalog “Works in Lighthouses” (5 works)."
    assert fetcher.session.calls == [TAG_URL]


def test_run_job_makes_a_catalog_from_a_saved_listing_page(tmp_path):
    result = run_job(Job("file", file=FIXTURES / "listing_bookmarks.html"), tmp_path, BundleOptions())
    assert isinstance(result, CatalogResult)
    assert (result.name, result.works, result.total) == ("Bookmarks by harrow_reader", 2, 2)
    head, works = read_catalog(result.path)
    assert "source" not in head and [w["title"] for w in works] == ["What the Fog Kept",
                                                                   "A Field Guide to Tides"]
    # importing the page again updates the same file
    again = run_job(Job("file", file=FIXTURES / "listing_bookmarks.html"), tmp_path, BundleOptions())
    assert again.path == result.path and again.updated_existing
    # a saved story is still a story
    story = run_job(Job("file", file=FIXTURES / "download.html"), tmp_path, BundleOptions())
    assert not isinstance(story, CatalogResult) and (story.path / "ch01.txt").is_file()


# -- on the PSP --------------------------------------------------------------

def test_catalogs_are_copied_next_to_the_books_folder(fixture_html, tmp_path):
    library, books = tmp_path / "library", resolve_books_dir(tmp_path / "stick")
    assert send_catalogs(library, books) == 0 and not books.parent.exists()
    result = write_catalog(tag_catalog(fixture_html), library, today=DAY)

    assert send_catalogs(library, books) == 1
    copy = books.parent / CATALOG_FOLDER / result.path.name
    assert copy.read_bytes() == result.path.read_bytes()
    # a catalog made on another computer is not this library's to remove
    (copy.parent / "From_elsewhere.txt").write_text("format: 1\n", encoding="utf-8")
    assert send_catalogs(library, books) == 1 and (copy.parent / "From_elsewhere.txt").exists()

    delete_catalog(tmp_path / "library" / "not_a_catalog.txt", books)
    delete_catalog(result.path, books)
    assert not result.path.exists() and not copy.exists()

    # one catalog at a time
    result = write_catalog(tag_catalog(fixture_html), library, today=DAY)
    assert send_catalog(result.path, books) == copy and copy.read_bytes() == result.path.read_bytes()


def test_requests_file(tmp_path):
    books = resolve_books_dir(tmp_path)
    assert read_requests(books) == []
    books.parent.mkdir(parents=True)
    path = books.parent / "requests.txt"
    # as the reader writes it - and as an editor on Windows might leave it
    path.write_bytes("﻿4000000004\tWhat the Fog Kept\r\n4000000002\tSalt and Signal Fires\r\n"
                     "# a note\r\n\r\nnot a number\tx\r\n4000000004\tagain\r\n61971136\r\n0\tnothing\r\n"
                     .encode("utf-8"))
    requests = read_requests(books)
    assert requests == [Request("4000000004", "What the Fog Kept"),
                        Request("4000000002", "Salt and Signal Fires"), Request("61971136")]
    assert [r.label for r in requests] == ["What the Fog Kept", "Salt and Signal Fires", "work 61971136"]

    assert remove_request(books, "4000000002") and not remove_request(books, "4000000002")
    assert path.read_bytes() == b"4000000004\tWhat the Fog Kept\n61971136\n"
    assert not remove_request(books, "")
    write_requests(books, [])
    assert not path.exists()


def test_a_story_that_reaches_the_psp_is_no_longer_asked_for(tmp_path):
    books = resolve_books_dir(tmp_path / "stick")
    story = run_job(Job("file", file=FIXTURES / "download.html"), tmp_path / "library", BundleOptions())
    work_id = read_meta(story.path)["work_id"]
    other = Request("4000000002", "Salt and Signal Fires")
    write_requests(books, [other, Request(work_id, "The one that is about to arrive")])

    send_to_psp(story.path, books)
    assert (books / story.path.name / "ch01.txt").is_file()
    assert read_requests(books) == [other]

    # with nothing asked for, sending is just sending
    write_requests(books, [])
    send_to_psp(story.path, books)
    assert not (books.parent / "requests.txt").exists()


# -- from the command line ---------------------------------------------------

def test_command_line_makes_and_sends_a_catalog(tmp_path, capsys):
    import psp_journal

    stick = tmp_path / "stick"
    saved = FIXTURES / "listing_tag.html"
    assert psp_journal.main([str(saved), "-o", str(tmp_path / "library"), "--send-to", str(stick)]) == 0
    made = tmp_path / "library" / CATALOG_FOLDER / "Works_in_Lighthouses.txt"
    copy = resolve_books_dir(stick).parent / CATALOG_FOLDER / made.name
    assert copy.read_bytes() == made.read_bytes()
    out = capsys.readouterr().out
    assert "5 works of 47" in out and "other pages" in out


def test_command_line_gets_what_the_psp_asked_for(tmp_path, fixture_html, monkeypatch, capsys):
    import psp_journal

    stick = tmp_path / "stick"
    books = resolve_books_dir(stick)
    write_requests(books, [Request("4242", "The Lighthouse Letters"), Request("4000000003", "Low Water")])
    fetcher, _, _ = make_fetcher([FakeResponse(200, fixture_html("site_multichapter.html")),
                                  FakeResponse(404, "gone")])
    monkeypatch.setattr("pspjournal.fetch.Fetcher", lambda **kw: fetcher)

    # one story arrives; the other no longer exists, which is a failure worth an exit code
    assert psp_journal.main(["--requests", "--send-to", str(stick), "-o", str(tmp_path / "library")]) == 1
    assert fetcher.session.calls == ["https://archiveofourown.org/works/4242?view_full_work=true",
                                     "https://archiveofourown.org/works/4000000003?view_full_work=true"]
    assert (books / "The_Lighthouse_Letters" / "ch03.txt").is_file()
    # neither is asked for any more: one is on the PSP, asking again for the other will not help
    assert read_requests(books) == []
    out = capsys.readouterr().out
    assert "The PSP asks for 2 stories." in out and "taken off the PSP's list" in out

    # with no PSP named and none connected there is nobody to ask
    assert psp_journal.main(["--requests"]) == 2
    assert "No PSP found" in capsys.readouterr().out


# -- pages saved from the browser ----------------------------------------------

def test_saved_pages_of_one_listing_add_up_to_one_catalog(tmp_path):
    def saved(name, html):
        path = tmp_path / name
        path.write_text(html, encoding="utf-8")
        return run_job(Job(name, file=path), tmp_path / "library", BundleOptions())

    def titles(result):
        return [(work["id"], work["title"]) for work in read_catalog(result.path)[1]]

    first = saved("page1.html", one_work_page(11, "One", next_href="/tags/T/works?page=2"))
    assert (first.works, first.total, first.updated_existing) == (1, 41, False)
    assert any("has 1 work of 41" in w and "other pages" in w for w in first.warnings)

    # the next page of the same listing goes into the same file, after the first
    second = saved("page2.html", one_work_page(22, "Two", next_href="/tags/T/works?page=3"))
    assert second.path == first.path and second.updated_existing and second.works == 2
    assert titles(second) == [("11", "One"), ("22", "Two")]
    head, _ = read_catalog(second.path)
    assert (head["works"], head["total"]) == ("2", "41") and "source" not in head

    # a page saved again brings its works up to date where they are
    again = saved("page1_later.html", one_work_page(11, "One, retitled"))
    assert titles(again) == [("11", "One, retitled"), ("22", "Two")]
    assert again.warnings == []                     # that page was the listing's last
    # ... and what the reader reads is still one well-formed file
    text = again.path.read_text(encoding="utf-8")
    assert text.count("{work=") == 2 and text.endswith("\n") and "\n\n\n" not in text

    # a listing fetched by its link is a snapshot: it replaces what it had
    fetcher, _, _ = make_fetcher([FakeResponse(200, one_work_page(33, "Three"))])
    linked = run_job(Job("link", listing=TAG_URL), tmp_path / "library", BundleOptions(), fetcher=fetcher)
    relinked_fetcher, _, _ = make_fetcher([FakeResponse(200, one_work_page(44, "Four"))])
    relinked = run_job(Job("link", listing=TAG_URL), tmp_path / "library", BundleOptions(),
                       fetcher=relinked_fetcher)
    assert relinked.path == linked.path != again.path
    assert titles(relinked) == [("44", "Four")]


def test_a_busy_archive_gives_advice_that_fits_a_listing():
    from pspjournal.fetch import BusyError

    fetcher, _, _ = make_fetcher([FakeResponse(429)], max_attempts=1)
    with pytest.raises(BusyError, match=r"save it \(Ctrl\+S\)"):
        build_catalog(TAG_URL, fetcher)
