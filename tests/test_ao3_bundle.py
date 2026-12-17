import re

import pytest

from pspjournal.ao3 import (AdultContentError, NotAWorkError, extract_work_id, is_series_link,
                        parse_work, work_url)
from pspjournal.bundle import BundleOptions, read_meta, write_bundle


# -- links -------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "https://archiveofourown.org/works/61971136/chapters/158469586",
    "https://archiveofourown.org/works/61971136",
    "http://archiveofourown.org/works/61971136?view_adult=true#workskin",
    "archiveofourown.org/works/61971136",
    "https://www.archiveofourown.org/works/61971136/",
    "https://archiveofourown.org/collections/Some_Fest/works/61971136",
    "https://ao3.org/works/61971136",
    "  61971136  ",
])
def test_extract_work_id(text):
    assert extract_work_id(text) == "61971136"


@pytest.mark.parametrize("text", [
    "https://archiveofourown.org/series/12345",
    "https://archiveofourown.org/users/someone",
    "https://example.com/works/123",
    "hello",
    "",
])
def test_extract_work_id_rejects(text):
    assert extract_work_id(text) is None


def test_series_links_are_recognised():
    assert is_series_link("https://archiveofourown.org/series/12345")
    assert not is_series_link("https://archiveofourown.org/works/12345")


def test_work_url():
    assert work_url("7") == "https://archiveofourown.org/works/7"
    assert work_url("7", full=True, adult=True) == \
        "https://archiveofourown.org/works/7?view_full_work=true&view_adult=true"


# -- parsing -----------------------------------------------------------------

def test_parse_site_page(fixture_html):
    work = parse_work(fixture_html("site_multichapter.html"))
    assert work.work_id == "4242"
    assert work.title == "The Lighthouse Letters"
    assert work.authors == ["Wren_Hollow"]
    assert work.meta["rating"] == "General Audiences"
    assert work.meta["characters"] == "Mara Quill, Tobias Reed"
    assert work.meta["tags"] == "Epistolary, Text Messages, Slow Burn"
    assert work.meta["language"] == "English"
    assert work.meta["series"] == "Part 1 of Saltwater Post"
    assert work.meta["published"] == "2024-03-01" and work.meta["updated"] == "2024-04-12"
    assert work.meta["words"] == "1234" and work.meta["chapters"] == "3/?"
    assert work.meta["status"] == "Work in Progress"
    assert "writing back" in work.summary.get_text()
    assert "beta" in work.notes.get_text()
    assert "Thank you" in work.end_notes.get_text()
    assert [c.title for c in work.chapters] == ["The Box Under the Stairs", "", "Low Tide"]
    first = work.chapters[0]
    assert "An arrival" in first.summary.get_text()
    assert "Short one" in first.notes.get_text()
    assert "More soon" in first.end_notes.get_text()
    assert "salt-swollen" in first.body.get_text()
    assert ".breply" in work.skin_css and "#header" not in work.skin_css
    assert not work.partial


def test_parse_oneshot(fixture_html):
    work = parse_work(fixture_html("site_oneshot.html"), "https://archiveofourown.org/works/9001")
    assert work.work_id == "9001"
    assert work.title == "Tea at Four"
    assert work.author == "Anonymous"
    assert len(work.chapters) == 1 and work.chapters[0].title == ""
    assert work.meta["status"] == "Complete"


def test_parse_download_file(fixture_html):
    work = parse_work(fixture_html("download.html"))
    assert work.work_id == "4242"
    assert work.url == "https://archiveofourown.org/works/4242"
    assert work.title == "The Lighthouse Letters"
    assert work.authors == ["Wren_Hollow"]
    assert work.meta["characters"] == "Mara Quill, Tobias Reed"
    assert work.meta["series"] == "Part 1 of Saltwater Post"
    assert work.meta["words"] == "1234" and work.meta["chapters"] == "2/2"
    assert work.meta["status"] == "Complete"
    assert "lighthouse" in work.summary.get_text()
    assert "prompt" in work.notes.get_text()
    assert "Thank you" in work.end_notes.get_text()
    assert [c.title for c in work.chapters] == ["The Box Under the Stairs", ""]
    first = work.chapters[0]
    assert "An arrival" in first.summary.get_text()
    assert "Short one" in first.notes.get_text()
    assert "More soon" in first.end_notes.get_text()
    assert "key stuck" in first.body.get_text()
    assert "midnight" in work.chapters[1].body.get_text()


def test_partial_work_is_flagged(fixture_html):
    html = fixture_html("site_multichapter.html")
    start = html.index('<div class="chapter" id="chapter-2">')
    end = html.index('<div class="afterword')
    work = parse_work(html[:start] + "</div>" + html[end:])
    assert len(work.chapters) == 1 and work.partial


def test_adult_interstitial_raises(fixture_html):
    with pytest.raises(AdultContentError):
        parse_work(fixture_html("adult_interstitial.html"))


def test_random_html_raises():
    with pytest.raises(NotAWorkError):
        parse_work("<html><body><p>Just a web page.</p></body></html>")


# -- writing -----------------------------------------------------------------

def test_bundle_layout_and_contents(fixture_html, tmp_path):
    work = parse_work(fixture_html("site_multichapter.html"))
    result = write_bundle(work, tmp_path)

    assert result.path == tmp_path / "The_Lighthouse_Letters"
    assert sorted(p.name for p in result.path.iterdir()) == \
        ["about.txt", "ch01.txt", "ch02.txt", "ch03.txt", "meta.txt"]
    assert result.chapters == 3 and result.words > 50 and not result.warnings

    raw = (result.path / "meta.txt").read_bytes()
    assert b"\r" not in raw and not raw.startswith(b"\xef\xbb\xbf")
    meta_text = raw.decode("utf-8")
    head, toc = meta_text.split("[chapters]\n")
    meta = read_meta(result.path)
    assert meta["format"] == "1"
    assert meta["title"] == "The Lighthouse Letters"
    assert meta["author"] == "Wren_Hollow"
    assert meta["work_id"] == "4242"
    assert meta["chapters"] == "3" and meta["chapters_planned"] == "3/?"
    assert meta["summary"].startswith("Mara inherits a lighthouse")
    rows = [line.split("\t") for line in toc.strip().split("\n")]
    assert [r[0] for r in rows] == ["ch01.txt", "ch02.txt", "ch03.txt"]
    assert [r[2] for r in rows] == ["The Box Under the Stairs", "", "Low Tide"]
    assert all(r[1].isdigit() for r in rows)
    assert sum(int(r[1]) for r in rows) == result.words == int(meta["words"])

    ch1 = (result.path / "ch01.txt").read_text(encoding="utf-8")
    assert ch1.startswith("{h1}{center}Chapter 1: The Box Under the Stairs\n\n{h3}Summary\n\n{quote}{dim}An arrival.")
    assert "{h3}Notes\n\n{quote}{dim}Short one to start.\n\n{hr}\n\n" in ch1
    assert "salt-swollen groan — and Mara" in ch1
    assert "“Hello?” she called. Nothing answered… except the sea." in ch1
    assert "{center}* * *" in ch1
    assert "{quote}{m}Dear T.," in ch1 and "{quote}{right}{m}— E." in ch1
    assert "{b}three{/b} times. {fg=1A6B8A}The tide kept its own counsel." in ch1
    assert ch1.rstrip().endswith("{hr}\n\n{h3}Notes\n\n{quote}{dim}More soon.")
    assert "Chapter Text" not in ch1

    ch2 = (result.path / "ch02.txt").read_text(encoding="utf-8")
    assert ch2.startswith("{h1}{center}Chapter 2\n\n")
    assert "{bubble=L:E5E5EA:2A2A2A}You found the box." in ch2
    assert "{bubble=R:1289FE:FFFFFF}Who is this??" in ch2
    assert "Unknown: " not in ch2 and "\U0001f30a" in ch2

    ch3 = (result.path / "ch03.txt").read_text(encoding="utf-8")
    assert "Morning came grey and flat.\nThe gulls argued.\n\nTobias was waiting" in ch3
    assert ch3.rstrip().endswith("{h3}Notes\n\n{quote}{dim}Thank you for reading.")

    about = (result.path / "about.txt").read_text(encoding="utf-8")
    assert about.startswith("{h1}{center}The Lighthouse Letters\n\n{center}by Wren_Hollow\n\n{hr}")
    assert "{b}Fandom: {/b}Original Work" in about and "{b}Chapters: {/b}3/?" in about
    assert "{quote}Someone, it turns out, is still {i}writing back{/i}." in about

    # no line of any file may be something the reader cannot parse
    for path in result.path.glob("*.txt"):
        for line in path.read_text(encoding="utf-8").split("\n"):
            assert line == line.strip(" "), (path.name, line)


def test_bundle_options(fixture_html, tmp_path):
    work = parse_work(fixture_html("site_multichapter.html"))
    result = write_bundle(work, tmp_path, BundleOptions(include_notes=False, ascii_punctuation=True))
    ch1 = (result.path / "ch01.txt").read_text(encoding="utf-8")
    assert "Summary" not in ch1 and "Short one" not in ch1 and "More soon" not in ch1
    assert '"Hello?" she called. Nothing answered... except the sea.' in ch1
    assert "groan -- and Mara" in ch1
    assert ch1.isascii()


def test_oneshot_uses_the_work_title_as_heading(fixture_html, tmp_path):
    work = parse_work(fixture_html("site_oneshot.html"))
    result = write_bundle(work, tmp_path)
    text = (result.path / "ch01.txt").read_text(encoding="utf-8")
    assert text == "{h1}{center}Tea at Four\n\nThe kettle clicked off.\n\n{gap}\n\n“Milk?” — “Always.”\n"


def test_redownload_updates_in_place_and_keeps_the_save(fixture_html, tmp_path):
    html = fixture_html("site_multichapter.html")
    first = write_bundle(parse_work(html), tmp_path)
    (first.path / "save.dat").write_bytes(b"progress")
    (first.path / "ch09.txt").write_text("stale", encoding="utf-8")

    second = write_bundle(parse_work(html), tmp_path)
    assert second.path == first.path and second.updated_existing
    assert (second.path / "save.dat").read_bytes() == b"progress"
    assert not (second.path / "ch09.txt").exists()
    assert len(list(tmp_path.iterdir())) == 1


def test_same_title_different_work_gets_its_own_folder(fixture_html, tmp_path):
    html = fixture_html("site_multichapter.html")
    a = write_bundle(parse_work(html), tmp_path)
    other = parse_work(html.replace("4242", "5151"))
    b = write_bundle(other, tmp_path)
    assert a.path != b.path and b.path.name == "The_Lighthouse_Letters_5151"


def test_many_chapters_widen_the_file_names(fixture_html, tmp_path):
    work = parse_work(fixture_html("site_oneshot.html"))
    work.chapters = [work.chapters[0]] * 120
    result = write_bundle(work, tmp_path)
    names = sorted(p.name for p in result.path.glob("ch*.txt"))
    assert names[0] == "ch001.txt" and names[-1] == "ch120.txt" and len(names) == 120


def test_unsupported_script_warning(tmp_path):
    body = "中文" * 200
    html = f"""<div id="workskin"><div class="preface group"><h2 class="title heading">T</h2></div>
               <div id="chapters"><div class="userstuff"><p>{body}</p></div></div></div>"""
    result = write_bundle(parse_work(html), tmp_path)
    assert any("cannot draw" in w for w in result.warnings)


def test_chapter_files_contain_only_known_tags(fixture_html, tmp_path):
    known = re.compile(r"\{(?:/?(?:b|i|u|s|m|sm|fg|bg)|h[123]|center|right|dim|hr|gap|quote(?:=\d)?|"
                       r"indent=\d|(?:fg|bg)=[0-9A-F]{6}|bubble=[LRCF]:[0-9A-F]{6}:[0-9A-F]{6})\}")
    result = write_bundle(parse_work(fixture_html("site_multichapter.html")), tmp_path)
    for path in result.path.glob("*.txt"):
        if path.name == "meta.txt":
            continue
        text = path.read_text(encoding="utf-8").replace("{{", "")
        assert known.sub("", text).count("{") == 0, path.name
