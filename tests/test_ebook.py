"""Books from files: what kind a file is, EPUB, FictionBook, text, Markdown, web pages."""

from __future__ import annotations

import struct
import zipfile
from pathlib import Path

import pytest

from pspjournal.bundle import BundleOptions, read_meta
from pspjournal.ebook import (BookError, ProtectedBookError, UnreadableScriptError, finish, html_book,
                              kind_of, read_book)
from pspjournal.pipeline import Job, run_job
from pspjournal.plaintext import is_heading, markdown_to_html

FIXTURES = Path(__file__).resolve().parent / "fixtures"

LONG = ("It was a long evening, and nobody in the house could quite say afterwards how it had "
        "begun or who had been the first to speak of leaving. The rain went on against the "
        "windows, and the lamp was lit early. ")


# ---------------------------------------------------------------------------
# making books to read
# ---------------------------------------------------------------------------

CONTAINER = """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles><rootfile full-path="OEBPS/book.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>"""


def page(body: str, head: str = "") -> str:
    return ('<?xml version="1.0" encoding="utf-8"?>\n<html xmlns="http://www.w3.org/1999/xhtml" '
            'xmlns:epub="http://www.idpf.org/2007/ops"><head><title>t</title>' + head
            + "</head><body>" + body + "</body></html>")


def make_epub(path: Path, pages: dict[str, str], *, metadata: str = "", nav: str = "",
              ncx: str = "", extra: dict[str, str] | None = None, spine: str = "",
              version: str = "3.0") -> Path:
    """An EPUB with ``pages`` (file name -> XHTML) in that order."""
    items = "".join(f'<item id="p{i}" href="{name}" media-type="application/xhtml+xml"/>'
                    for i, name in enumerate(pages))
    refs = spine or "".join(f'<itemref idref="p{i}"/>' for i in range(len(pages)))
    toc = ""
    if nav:
        items += '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
    if ncx:
        items += '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
        toc = ' toc="ncx"'
    if extra and "style.css" in extra:
        items += '<item id="css" href="style.css" media-type="text/css"/>'
    opf = f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="{version}" unique-identifier="id">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:opf="http://www.idpf.org/2007/opf">
    <dc:identifier id="id">urn:uuid:1</dc:identifier>
    {metadata or '<dc:title>The Long Evening</dc:title><dc:creator>Ada Winter</dc:creator><dc:language>en</dc:language>'}
  </metadata>
  <manifest>{items}</manifest>
  <spine{toc}>{refs}</spine>
</package>"""
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", CONTAINER)
        z.writestr("OEBPS/book.opf", opf)
        for name, text in pages.items():
            z.writestr("OEBPS/" + name, text)
        if nav:
            z.writestr("OEBPS/nav.xhtml", page(f'<nav epub:type="toc"><ol>{nav}</ol></nav>'))
        if ncx:
            z.writestr("OEBPS/toc.ncx", ncx)
        for name, text in (extra or {}).items():
            z.writestr(name if name.startswith("META-INF/") else "OEBPS/" + name, text)
    return path


def chapters_of(work) -> list[tuple[str, str]]:
    return [(c.title, " ".join(c.body.get_text(" ").split())) for c in work.chapters]


def story(tmp_path: Path, file: Path) -> tuple[dict[str, str], list[str], Path]:
    """Put ``file`` through the whole pipeline: its meta, its chapter rows, its folder."""
    result = run_job(Job(label=file.name, file=file), tmp_path / "books", BundleOptions())
    lines = (result.path / "meta.txt").read_text(encoding="utf-8").split("\n")
    rows = [line for line in lines[lines.index("[chapters]") + 1:] if line]
    return read_meta(result.path), rows, result.path


# ---------------------------------------------------------------------------
# what kind of file
# ---------------------------------------------------------------------------

def test_a_file_is_what_is_in_it_not_what_it_is_called(tmp_path):
    epub = make_epub(tmp_path / "novel.txt", {"a.xhtml": page("<p>x</p>")})
    assert kind_of(epub) == "epub"
    text = tmp_path / "notes.epub"
    text.write_text("Just some words.\n", encoding="utf-8")
    assert kind_of(text) == "text"


@pytest.mark.parametrize("name, data, kind", [
    ("book.fb2", b'<?xml version="1.0"?><FictionBook xmlns="x"><body/></FictionBook>', "fb2"),
    ("page.html", b"<!DOCTYPE html><html><body><p>x</p></body></html>", "html"),
    ("page.dat", b'<?xml version="1.0"?>\n<html xmlns="http://www.w3.org/1999/xhtml"><body/></html>', "html"),
    ("piece.html", b"<p>only a piece of a page</p>", "html"),
    ("story.txt", b"Chapter 1\n\nIt began.\n", "text"),
    ("story.md", b"# A title\n\nIt began.\n", "markdown"),
    ("wide.txt", "Chapter 1\n\nIt began.\n".encode("utf-16"), "text"),
    ("paper.pdf", b"%PDF-1.7\n", "pdf"),
    ("old.mobi", b"\0" * 60 + b"BOOKMOBI" + b"\0" * 20, "kindle"),
    ("bought.kfx", b"\xeaDRMION\xee\x00\x01", "kfx"),
    ("letter.rtf", b"{\\rtf1\\ansi Hello}", "rtf"),
    ("loan.acsm", b'<fulfillmentToken xmlns="http://ns.adobe.com/adept"></fulfillmentToken>', "acsm"),
    ("comic.cbr", b"Rar!\x1a\x07\x00", "comic"),
    ("cover.jpg", b"\xff\xd8\xff\xe0\0\x10JFIF", "picture"),
    ("thing.bin", b"\x00\x01\x02\x03\x04\x05", "unknown"),
])
def test_kinds(tmp_path, name, data, kind):
    path = tmp_path / name
    path.write_bytes(data)
    assert kind_of(path) == kind


def test_kinds_of_zip(tmp_path):
    def zipped(name: str, members: dict[str, str]) -> Path:
        with zipfile.ZipFile(tmp_path / name, "w") as z:
            for member, text in members.items():
                z.writestr(member, text)
        return tmp_path / name

    assert kind_of(zipped("a.zip", {"book.fb2": "<FictionBook/>"})) == "fb2"
    assert kind_of(zipped("b.docx", {"word/document.xml": "<w/>"})) == "docx"
    assert kind_of(zipped("c.cbz", {"001.jpg": "x", "002.png": "x", "info.xml": "x"})) == "comic"
    assert kind_of(zipped("d.zip", {"readme.txt": "x", "data.bin": "x"})) == "unknown"
    broken = tmp_path / "e.epub"
    broken.write_bytes(b"PK\x03\x04 this is not a zip at all")
    assert kind_of(broken) == "unknown"


@pytest.mark.parametrize("name, data, says", [
    ("paper.pdf", b"%PDF-1.7\n", "is a PDF"),
    ("old.doc", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 40, "old kind (.doc)"),
    ("comic.cbr", b"Rar!\x1a\x07\x00", "archive of pictures"),
    ("thing.bin", b"\x00\x01\x02\x03", "cannot tell what kind of file"),
])
def test_a_file_that_is_no_book_is_refused_in_plain_words(tmp_path, name, data, says):
    path = tmp_path / name
    path.write_bytes(data)
    with pytest.raises(BookError) as failed:
        read_book(path)
    assert says in str(failed.value) and name in str(failed.value)
    assert "EPUB" in str(failed.value) or ".docx" in str(failed.value)    # ... and says what is read


# ---------------------------------------------------------------------------
# EPUB
# ---------------------------------------------------------------------------

def a_novel(tmp_path: Path, **kw) -> Path:
    pages = {
        "cover.xhtml": page('<div><img src="cover.jpg"/></div>'),
        "title.xhtml": page("<h1>The Long Evening</h1><p>by Ada Winter</p>"),
        "contents.xhtml": page('<h2>Contents</h2><p><a href="one.xhtml">Chapter One</a></p>'
                               '<p><a href="two.xhtml#second">Chapter Two</a></p>'
                               '<p><a href="two.xhtml#third">The Last</a></p>'),
        "one.xhtml": page(f'<div class="chapter"><h2>Chapter One</h2><p class="first">{LONG}</p>'
                          f'<p>{LONG}<span class="it">quietly</span></p></div>'),
        "one-b.xhtml": page(f"<p>And it went on in a second file. {LONG}</p>"),
        "two.xhtml": page(f'<section><h2 id="second">Chapter Two</h2><p>Second. {LONG}</p>'
                          f'<h2 id="third">III</h2><p>Third. {LONG}</p></section>'),
    }
    nav = ('<li><a href="title.xhtml">The Long Evening</a></li>'
           '<li><a href="contents.xhtml">Contents</a></li>'
           '<li><a href="one.xhtml">Chapter One</a></li>'
           '<li><a href="two.xhtml#second">Chapter Two</a></li>'
           '<li><a href="two.xhtml#third">The Last</a></li>')
    css = ".it { font-style: italic } body { color: #000; background: #fff } p.first { color: #333333 }"
    return make_epub(tmp_path / "novel.epub", pages, nav=nav, extra={"style.css": css}, **kw)


def test_an_epubs_chapters_are_its_table_of_contents(tmp_path):
    work = read_book(a_novel(tmp_path))
    assert work.source == "epub"
    assert (work.title, work.authors) == ("The Long Evening", ["Ada Winter"])
    assert work.meta["language"] == "English"
    chapters = chapters_of(work)
    # the cover, the title page and the printed contents are not chapters
    assert [title for title, _ in chapters] == ["Chapter One", "Chapter Two", "The Last"]
    one, two, last = (text for _, text in chapters)
    assert one.startswith("It was a long evening")          # its own heading is not there twice
    assert "And it went on in a second file." in one         # a file with no entry goes on
    assert two.startswith("Second.") and "Third." not in two  # one file, cut where the entries point
    assert last.startswith("III Third.")                     # a heading that says something else stays


def test_an_epub_becomes_a_story_folder(tmp_path):
    meta, rows, folder = story(tmp_path, a_novel(tmp_path))
    assert meta["title"] == "The Long Evening" and meta["author"] == "Ada Winter"
    assert meta["source"] == "epub" and meta["language"] == "English"
    assert "work_id" not in meta and "url" not in meta
    assert [row.split("\t")[0] for row in rows] == ["ch01.txt", "ch02.txt", "ch03.txt"]
    assert [row.split("\t")[2] for row in rows] == ["Chapter One", "Chapter Two", "The Last"]
    first = (folder / "ch01.txt").read_text(encoding="utf-8")
    assert first.startswith("{h1}{center}Chapter One\n")     # not "Chapter 1: Chapter One"
    assert "{i}quietly\n" in first                           # the book's stylesheet is read
    assert "{fg=" not in first and "{bg=" not in first       # but its colours are for paper
    about = (folder / "about.txt").read_text(encoding="utf-8")
    assert "The Long Evening" in about and "by Ada Winter" in about and "English" in about


def test_reading_a_book_again_renews_its_folder_and_another_authors_gets_its_own(tmp_path):
    first = story(tmp_path, a_novel(tmp_path))[2]
    assert story(tmp_path, a_novel(tmp_path))[2] == first
    other = a_novel(tmp_path, metadata="<dc:title>The Long Evening</dc:title><dc:creator>B. Other</dc:creator>")
    assert story(tmp_path, other)[2] != first


def test_epub_2_contents_and_what_a_book_says_of_itself(tmp_path):
    ncx = """<?xml version="1.0"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/"><navMap>
      <navPoint id="a" playOrder="1"><navLabel><text>Part One</text></navLabel><content src="part.xhtml"/>
        <navPoint id="b" playOrder="2"><navLabel><text>The Arrival</text></navLabel><content src="a.xhtml"/></navPoint>
      </navPoint>
      <navPoint id="c" playOrder="3"><navLabel><text>The Leaving</text></navLabel><content src="b.xhtml"/></navPoint>
    </navMap></ncx>"""
    metadata = """<dc:title>Tides &amp; Tables</dc:title>
      <dc:creator opf:role="ill">I. Llustrator</dc:creator><dc:creator opf:role="aut">Ada Winter</dc:creator>
      <dc:language>fr-FR</dc:language><dc:publisher>Harbour Press</dc:publisher>
      <dc:date opf:event="publication">1921-05-04T00:00:00Z</dc:date>
      <dc:description>&lt;p&gt;A year by the &lt;i&gt;sea&lt;/i&gt;.&lt;/p&gt;</dc:description>
      <meta name="calibre:series" content="Harbour Books"/><meta name="calibre:series_index" content="2.0"/>"""
    pages = {"part.xhtml": page("<h1>Part One</h1>"),
             "a.xhtml": page(f"<h2>The Arrival</h2><p>{LONG}</p>"),
             "b.xhtml": page(f"<h2>The Leaving</h2><p>{LONG}</p>")}
    work = read_book(make_epub(tmp_path / "old.epub", pages, ncx=ncx, metadata=metadata, version="2.0"))
    assert work.title == "Tides & Tables" and work.authors == ["Ada Winter"]
    assert work.meta == {"language": "French", "publisher": "Harbour Press",
                         "published": "1921-05-04", "series": "Harbour Books #2"}
    assert work.summary.get_text() == "A year by the sea."
    chapters = chapters_of(work)
    assert [title for title, _ in chapters] == ["The Arrival", "The Leaving"]
    # a part's heading, too short to be a chapter, opens the chapter after it
    assert chapters[0][1].startswith("Part One It was a long evening")


def test_epub_3_series_and_main_title(tmp_path):
    metadata = """<dc:title id="t1">A Subtitle</dc:title><dc:title id="t2">The Real Title</dc:title>
      <meta refines="#t1" property="title-type">subtitle</meta>
      <meta refines="#t2" property="title-type">main</meta>
      <dc:creator id="c1">Ed Itor</dc:creator><meta refines="#c1" property="role">edt</meta>
      <dc:creator id="c2">Ada Winter</dc:creator><meta refines="#c2" property="role">aut</meta>
      <meta property="belongs-to-collection" id="s">Harbour Books</meta>
      <meta refines="#s" property="group-position">3</meta>"""
    work = read_book(make_epub(tmp_path / "b.epub", {"a.xhtml": page(f"<p>{LONG}</p>")}, metadata=metadata))
    assert work.title == "The Real Title" and work.authors == ["Ada Winter"]
    assert work.meta["series"] == "Harbour Books #3"


def test_an_epub_with_no_contents_has_a_chapter_for_each_file(tmp_path):
    pages = {"a.xhtml": page(f"<h1>Morning</h1><p>{LONG}</p>"),
             "b.xhtml": page(f"<p>No heading here. {LONG}</p>"),
             "c.xhtml": page(f"<h1>Night</h1><p>{LONG}</p>")}
    meta, rows, folder = story(tmp_path, make_epub(tmp_path / "plain.epub", pages))
    assert [row.split("\t")[2] for row in rows] == ["Morning", "", "Night"]
    second = (folder / "ch02.txt").read_text(encoding="utf-8")
    assert second.startswith("{h1}{center}Chapter 2\n")


def test_pages_marked_as_asides_come_last(tmp_path):
    pages = {"notes.xhtml": page(f"<h1>Answers</h1><p>{LONG}</p>"),
             "a.xhtml": page(f"<h1>Questions</h1><p>{LONG}</p>")}
    spine = '<itemref idref="p0" linear="no"/><itemref idref="p1"/>'
    work = read_book(make_epub(tmp_path / "quiz.epub", pages, spine=spine))
    assert [c.title for c in work.chapters] == ["Questions", "Answers"]


def test_footnotes_go_to_the_end_of_their_chapter(tmp_path):
    body = (f'<h1>One</h1><p>{LONG}<a epub:type="noteref" href="#n1"><sup>1</sup></a></p>'
            f'<aside epub:type="footnote" id="n1"><p>1. The lamp was oil.</p></aside><p>After. {LONG}</p>')
    result = run_job(Job(label="n", file=make_epub(tmp_path / "n.epub", {"a.xhtml": page(body)})),
                     tmp_path / "books", BundleOptions())
    text = (result.path / "ch01.txt").read_text(encoding="utf-8")
    assert "[1]" in text
    assert text.index("After.") < text.index("{h3}Notes") < text.index("The lamp was oil.")


def test_page_numbers_of_the_printed_book_and_bare_pictures_are_left_out(tmp_path):
    body = (f'<p>{LONG}<span class="pagenum">[Pg 12]</span><span epub:type="pagebreak" title="13"/>'
            f'<img src="a.png"/><img src="b.png" alt="A map of the bay"/></p>')
    work = read_book(make_epub(tmp_path / "p.epub", {"a.xhtml": page(body)}))
    text = str(work.chapters[0].body)
    assert "Pg 12" not in text and "a.png" not in text and "A map of the bay" in text


ENCRYPTED = """<?xml version="1.0"?><encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container"
  xmlns:enc="http://www.w3.org/2001/04/xmlenc#"><enc:EncryptedData>
  <enc:EncryptionMethod Algorithm="{}"/><enc:CipherData><enc:CipherReference URI="OEBPS/a.xhtml"/>
  </enc:CipherData></enc:EncryptedData></encryption>"""


@pytest.mark.parametrize("extra", [
    {"META-INF/encryption.xml": ENCRYPTED.format("http://www.w3.org/2001/04/xmlenc#aes128-cbc")},
    {"META-INF/encryption.xml": "<encryption><not closed"},
    {"META-INF/license.lcpl": "{}"},
])
def test_a_protected_epub_is_refused_and_nothing_is_written(tmp_path, extra):
    book = make_epub(tmp_path / "bought.epub", {"a.xhtml": page(f"<p>{LONG}</p>")}, extra=extra)
    with pytest.raises(ProtectedBookError) as failed:
        run_job(Job(label="b", file=book), tmp_path / "books", BundleOptions())
    assert "copy-protected" in str(failed.value) and "bought.epub" in str(failed.value)
    assert not (tmp_path / "books").exists()


def test_scrambled_fonts_are_not_protection(tmp_path):
    extra = {"META-INF/encryption.xml": ENCRYPTED.format("http://www.idpf.org/2008/embedding")}
    work = read_book(make_epub(tmp_path / "fonts.epub", {"a.xhtml": page(f"<p>{LONG}</p>")}, extra=extra))
    assert len(work.chapters) == 1


def test_a_ticket_for_a_protected_book_is_said_to_be_one(tmp_path):
    ticket = tmp_path / "URLLink.acsm"
    ticket.write_text('<fulfillmentToken xmlns="http://ns.adobe.com/adept"/>', encoding="utf-8")
    with pytest.raises(ProtectedBookError) as failed:
        read_book(ticket)
    assert "ticket" in str(failed.value)


def test_a_book_of_pictures_is_not_a_book_of_text(tmp_path):
    fixed = make_epub(tmp_path / "fixed.epub", {"a.xhtml": page(f"<p>{LONG}</p>")},
                      metadata='<dc:title>T</dc:title><meta property="rendition:layout">pre-paginated</meta>')
    comic = make_epub(tmp_path / "comic.epub",
                      {f"p{i}.xhtml": page(f'<div><img src="{i}.jpg" alt="page {i}"/></div>') for i in range(12)})
    for book in (fixed, comic):
        with pytest.raises(BookError) as failed:
            read_book(book)
        assert "book of pictures" in str(failed.value)


def test_a_damaged_epub_says_so(tmp_path):
    cut_short = tmp_path / "cut.epub"
    cut_short.write_bytes(a_novel(tmp_path).read_bytes()[:900])
    with zipfile.ZipFile(tmp_path / "empty.epub", "w") as z:
        z.writestr("META-INF/container.xml", "<container/>")
    for book in (cut_short, tmp_path / "empty.epub"):
        assert kind_of(book) in ("epub", "unknown")
        with pytest.raises(BookError):
            read_book(book, "epub")


# ---------------------------------------------------------------------------
# FictionBook
# ---------------------------------------------------------------------------

FB2 = """<?xml version="1.0" encoding="{encoding}"?>
<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0" xmlns:l="http://www.w3.org/1999/xlink">
<description><title-info>
  <genre>prose</genre>
  <author><first-name>Ada</first-name><middle-name>M.</middle-name><last-name>Winter</last-name></author>
  <author><nickname>seagull</nickname></author>
  <book-title>{title}</book-title>
  <annotation><p>A year by the <emphasis>sea</emphasis>.</p></annotation>
  <date value="1921-05-04">1921</date><lang>{lang}</lang>
  <sequence name="Harbour Books" number="2"/>
</title-info><publish-info><publisher>Harbour Press</publisher></publish-info></description>
<body>
  <title><p>{title}</p></title>
  <epigraph><p>All tides turn.</p><text-author>A sailor</text-author></epigraph>
  <section><title><p>Part One</p></title>
    <section><title><p>Chapter 1</p><p>The Arrival</p></title>
      <p>{long}<a l:href="#n1" type="note">1</a> and <strong>bold</strong> <emphasis>slanted</emphasis>.</p>
      <empty-line/>
      <subtitle>* * *</subtitle>
      <poem><stanza><v>The tide comes in</v><v>The tide goes out</v></stanza><text-author>Anon</text-author></poem>
      <cite><p>A letter, quoted.</p></cite>
    </section>
    <section><title><p>Chapter 2</p></title><p>{long}</p><image l:href="#pic"/></section>
  </section>
</body>
<body name="notes"><title><p>Notes</p></title>
  <section id="n1"><title><p>1</p></title><p>The lamp was oil.</p></section>
  <section id="n2"><title><p>2</p></title><p>Never referred to.</p></section>
</body>
<binary id="pic" content-type="image/png">iVBORw0KGgo=</binary>
</FictionBook>"""


def test_a_fictionbook(tmp_path):
    path = tmp_path / "sea.fb2"
    path.write_text(FB2.format(encoding="utf-8", title="Tides", lang="en", long=LONG), encoding="utf-8")
    work = read_book(path)
    assert work.source == "fb2" and work.title == "Tides"
    assert work.authors == ["Ada M. Winter", "seagull"]
    assert work.meta == {"language": "English", "published": "1921", "series": "Harbour Books #2",
                         "publisher": "Harbour Press"}
    assert work.summary.get_text() == "A year by the sea."
    assert [c.title for c in work.chapters] == ["Chapter 1: The Arrival", "Chapter 2"]
    first = work.chapters[0]
    body = str(first.body)
    # the epigraph before the first part and the part's heading open the first chapter
    assert body.index("All tides turn.") < body.index("Part One") < body.index("It was a long evening")
    assert "[1]" in body and "<strong>bold</strong>" in body and "<em>slanted</em>" in body
    assert "The tide comes in<br/>The tide goes out" in body
    assert "<blockquote><p>A letter, quoted.</p></blockquote>" in body
    assert "iVBOR" not in body and "iVBOR" not in str(work.chapters[1].body)
    # the note that is referred to follows its chapter; the other is nowhere
    assert first.end_notes.get_text(" ").split() == ["[1]", "The", "lamp", "was", "oil."]
    assert work.chapters[1].end_notes is None


def test_a_fictionbook_in_an_old_russian_encoding_and_in_a_zip(tmp_path):
    words = "Был долгий вечер, и никто в доме не мог потом сказать, как он начался. " * 4
    data = FB2.format(encoding="windows-1251", title="Приливы", lang="ru", long=words).encode("cp1251")
    with zipfile.ZipFile(tmp_path / "sea.fb2.zip", "w") as z:
        z.writestr("sea.fb2", data)
    meta, rows, folder = story(tmp_path, tmp_path / "sea.fb2.zip")
    assert meta["title"] == "Приливы" and meta["source"] == "fb2" and meta["language"] == "Russian"
    assert "Был долгий вечер" in (folder / "ch01.txt").read_text(encoding="utf-8")


def test_a_fictionbook_without_sections_or_without_text(tmp_path):
    plain = tmp_path / "plain.fb2"
    plain.write_text(f"<FictionBook><body><p>{LONG}</p></body></FictionBook>", encoding="utf-8")
    work = read_book(plain)
    assert work.title == "plain" and work.authors == ["Unknown author"] and len(work.chapters) == 1
    empty = tmp_path / "empty.fb2"
    empty.write_text("<FictionBook><description/></FictionBook>", encoding="utf-8")
    with pytest.raises(BookError) as failed:
        read_book(empty)
    assert "No text" in str(failed.value)


# ---------------------------------------------------------------------------
# plain text
# ---------------------------------------------------------------------------

def wrapped(text: str, width: int = 70) -> str:
    import textwrap
    return "\n".join(textwrap.wrap(text, width))


GUTENBERG = f"""Title: The Long Evening

Author: Ada Winter

CONTENTS

 Chapter 1
 Chapter 2

CHAPTER I.

The Arrival

{wrapped(LONG * 2)}

{wrapped('She said it was _not_ so, and that was all. ' + LONG)}

    To Mrs. Saville,
    England

* * *

{wrapped(LONG)}

CHAPTER II.

{wrapped(LONG * 2)}
"""


def test_a_text_file_broken_at_a_margin(tmp_path):
    path = tmp_path / "pg123.txt"
    path.write_text(GUTENBERG, encoding="utf-8")
    work = read_book(path)
    assert work.source == "text"
    assert (work.title, work.authors) == ("The Long Evening", ["Ada Winter"])
    assert [c.title for c in work.chapters] == ["CHAPTER I: The Arrival", "CHAPTER II."]
    first = str(work.chapters[0].body)
    # what stood before the first chapter (too little to be one) opens it
    assert first.index("CONTENTS") < first.index("It was a long evening")
    paragraphs = work.chapters[0].body.find_all("p")
    assert any(p.get_text() == (LONG * 2).strip() for p in paragraphs)       # its lines are joined
    assert "<em>not</em>" in first
    assert "To Mrs. Saville,<br/>England" in first                          # short lines stay lines
    assert work.chapters[0].body.find("hr") is not None


def test_a_text_file_with_a_line_for_each_paragraph(tmp_path):
    path = tmp_path / "my_story-draft.txt"
    path.write_text(f"{LONG * 3}\n{LONG * 2}\n\n{LONG * 3}\n", encoding="cp1252")
    work = read_book(path)
    assert work.title == "my story-draft" and work.authors == ["Unknown author"]
    assert len(work.chapters) == 1 and len(work.chapters[0].body.find_all("p")) == 3


def test_a_text_file_with_paragraphs_begun_by_a_space(tmp_path):
    lines = wrapped(LONG * 2).split("\n")
    text = "\n".join(["  " + lines[0]] + lines[1:] + ["  " + lines[0]] + lines[1:])
    path = tmp_path / "indented.txt"
    path.write_text(text + "\n", encoding="utf-8")
    assert len(read_book(path).chapters[0].body.find_all("p")) == 2


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "cp1252"])
def test_text_in_any_usual_encoding(tmp_path, encoding):
    path = tmp_path / "t.txt"
    path.write_bytes(("“Café,” she said — naïvely. " + LONG * 2).encode(encoding))
    assert read_book(path).chapters[0].body.get_text().startswith("“Café,” she said — naïvely.")


@pytest.mark.parametrize("line", [
    "Chapter 1", "CHAPTER XII.", "Chapter Twenty-One", "Chapter 3: The Garden", "chapter four - the sea",
    "PART TWO", "Book III", "Letter 4", "Act 2", "Prologue", "EPILOGUE", "Epilogue: Ten Years On",
    "XIV", "IV.", "7", "12.",
])
def test_lines_that_head_a_chapter(line):
    assert is_heading(line)


@pytest.mark.parametrize("line", [
    "", "Part of me wanted to leave.", "Book two of the series was better than the first one.",
    "Chapter and verse,", "I am", "mix", "1921", "It was late.", "INTRODUCING MR. FOX",
    "Letter to the editor", "x" * 100,
])
def test_lines_that_do_not(line):
    assert not is_heading(line)


def test_one_heading_does_not_make_chapters(tmp_path):
    path = tmp_path / "t.txt"
    path.write_text(f"Chapter 1\n\n{wrapped(LONG * 2)}\n\n{wrapped(LONG)}\n", encoding="utf-8")
    work = read_book(path)
    assert len(work.chapters) == 1 and "Chapter 1" in work.chapters[0].body.get_text()


# ---------------------------------------------------------------------------
# Markdown and web pages
# ---------------------------------------------------------------------------

def test_markdown(tmp_path):
    path = tmp_path / "draft.md"
    path.write_text(f"""---
title: "The Long Evening"
author: Ada Winter
---

# The Long Evening

## Arrival

{LONG} It was **bold**, *slanted*, _also slanted_, ~~gone~~ and `code_here`.
A [link](https://example.com/a_b) keeps its words; ![a map](map.png) its description.

> Quoted. {LONG}

- one
- two

## Leaving

{LONG}

* * *

1. first
2. second
""", encoding="utf-8")
    work = read_book(path)
    assert work.source == "markdown"
    assert (work.title, work.authors) == ("The Long Evening", ["Ada Winter"])
    assert [c.title for c in work.chapters] == ["Arrival", "Leaving"]
    first, second = (str(c.body) for c in work.chapters)
    for piece in ("<strong>bold</strong>", "<em>slanted</em>", "<em>also slanted</em>", "<s>gone</s>",
                  "<code>code_here</code>", "A link keeps its words", 'alt="a map"',
                  "<blockquote><p>Quoted.", "<ul><li>one</li><li>two</li></ul>"):
        assert piece in first, piece
    assert "example.com" not in first and "<h2" not in first
    assert "<hr/>" in second and "<ol><li>first</li><li>second</li></ol>" in second


def test_markdown_details():
    html = markdown_to_html("Title\n=====\n\nSub\n---\n\nsnake_case_name and 2 * 3 * 4\n\n"
                            "```\n<b>not *this*</b>\n```\n\na < b & c\\*d\\*\n\nline one  \nline two")
    assert "<h1>Title</h1>" in html and "<h2>Sub</h2>" in html
    assert "snake_case_name and 2 * 3 * 4" in html
    assert "<pre>&lt;b&gt;not *this*&lt;/b&gt;</pre>" in html
    assert "a &lt; b &amp; c*d*" in html
    assert "line one<br>\nline two" in html


WEB_PAGE = f"""<!DOCTYPE html><html lang="en"><head><title>The Long Evening | Some Site</title>
<meta name="author" content="Ada Winter"><style>.s {{ font-style: italic }}</style>
<script>var hidden = "has been hidden";</script></head>
<body><nav><a href="/">Home</a> <a href="/latest">Latest</a></nav>
<article><h1>The Long Evening</h1>
<h2>Arrival</h2><p>{LONG} The key has been hidden, error 404.</p><p class="s">Slanted.</p>
<h2>Leaving</h2><p>{LONG}</p></article>
<footer>Site footer, all rights reserved, contact us, privacy.</footer></body></html>"""


def test_a_web_page(tmp_path):
    path = tmp_path / "saved.html"
    path.write_text(WEB_PAGE, encoding="utf-8")
    meta, rows, folder = story(tmp_path, path)
    assert meta["title"] == "The Long Evening | Some Site" and meta["author"] == "Ada Winter"
    assert meta["source"] == "html"
    assert [row.split("\t")[2] for row in rows] == ["Arrival", "Leaving"]
    text = "".join((folder / name).read_text(encoding="utf-8") for name in ("ch01.txt", "ch02.txt"))
    assert "{i}Slanted." in text
    assert "Home" not in text and "Site footer" not in text      # the text, without the site around it


def test_a_page_with_its_headings_in_a_box():
    work = html_book(f"<body><div id='top'>Top of the page</div><div id='text'><h2>One</h2><p>{LONG}</p>"
                     f"<h2>Two</h2><p>{LONG}</p></div><div id='end'>End of the page</div></body>")
    titles = [c.title for c in work.chapters]
    assert titles == ["", "One", "Two"]
    assert "Top of the page" in work.chapters[0].body.get_text()
    assert "End of the page" in work.chapters[2].body.get_text()


def test_a_story_saved_from_ao3_is_still_a_story_from_ao3(tmp_path):
    meta, rows, _ = story(tmp_path, FIXTURES / "download.html")
    assert "source" not in meta and meta["work_id"]
    with pytest.raises(Exception) as failed:
        story(tmp_path, FIXTURES / "adult_interstitial.html")
    assert "adult" in str(failed.value).lower()


# ---------------------------------------------------------------------------
# scripts the reader has no font for
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("words, script", [
    ("長い夜だった。家の誰も、それがどう始まったのか後で言えなかった。" * 5, "Japanese"),
    ("那是一个漫长的夜晚，屋里没有人能说清它是怎么开始的。" * 5, "Chinese"),
    ("긴 저녁이었고 집 안의 누구도 그것이 어떻게 시작되었는지 말할 수 없었다. " * 5, "Korean"),
    ("كانت أمسية طويلة ولم يستطع أحد في البيت أن يقول كيف بدأت. " * 5, "Arabic"),
    ("זה היה ערב ארוך ואיש בבית לא ידע לומר איך התחיל. " * 5, "Hebrew"),
])
def test_a_book_the_reader_has_no_font_for_is_refused(tmp_path, words, script):
    path = tmp_path / "book.txt"
    path.write_text(words, encoding="utf-8")
    with pytest.raises(UnreadableScriptError) as failed:
        run_job(Job(label="b", file=path), tmp_path / "books", BundleOptions())
    assert script in str(failed.value) and "no font" in str(failed.value)
    assert not (tmp_path / "books").exists()


@pytest.mark.parametrize("words", [
    "Был долгий вечер, и никто в доме не мог потом сказать, как он начался. " * 4,
    "Ήταν ένα μακρύ βράδυ και κανείς στο σπίτι δεν μπορούσε να πει πώς άρχισε. " * 4,
    "Đó là một buổi tối dài, và không ai trong nhà có thể nói nó bắt đầu thế nào. " * 4,
    LONG * 2 + "She said 長い夜 and nothing more. ",
])
def test_books_the_reader_has_fonts_for(tmp_path, words):
    path = tmp_path / "book.txt"
    path.write_text(words, encoding="utf-8")
    assert read_book(path).chapters


# ---------------------------------------------------------------------------
# what real books showed
# ---------------------------------------------------------------------------

def test_a_heading_with_its_chapters_name_on_the_line_under_it(tmp_path):
    path = tmp_path / "t.txt"
    path.write_text(f"CHAPTER I.\nDown the Rabbit-Hole\n\n{wrapped(LONG * 2)}\n\n"
                    f"CHAPTER II.\nThe Pool of Tears\n\n{wrapped(LONG * 2)}\n", encoding="utf-8")
    assert [c.title for c in read_book(path).chapters] == [
        "CHAPTER I: Down the Rabbit-Hole", "CHAPTER II: The Pool of Tears"]


def test_a_web_page_says_who_wrote_it_the_way_a_library_does():
    work = html_book('<html><head><title>Alice | Some Library</title>'
                     '<meta name="dc.title" content="Alice\'s Adventures">'
                     '<meta name="dc.creator" content="Carroll, Lewis, 1832-1898"></head>'
                     f"<body><p>{LONG}</p></body></html>")
    assert (work.title, work.authors) == ("Alice's Adventures", ["Lewis Carroll"])


def test_a_printed_contents_page_and_a_title_page_are_not_chapters():
    links = "".join(f'<p><a href="#c{i}">Chapter {i}: A Name</a></p>' for i in range(1, 9))
    work = html_book(
        "<html><head><title>The Long Evening</title><meta name='author' content='Ada Winter'></head><body>"
        f"<h2>About this edition</h2><p>{LONG}</p>"
        "<h2>The Long Evening</h2><p>by Ada M. Winter</p>"
        f"<h2>Contents</h2>{links}"
        f"<h2>Dedication</h2><p>For the keeper of the light.</p>"
        f"<h2 id='c1'>Chapter 1</h2><p>{LONG}</p><h2 id='c2'>Chapter 2</h2><p>{LONG}</p></body></html>")
    from pspjournal.ebook import finish
    chapters = chapters_of(finish(work, "x"))
    assert [title for title, _ in chapters] == ["About this edition", "Chapter 1", "Chapter 2"]
    # the dedication, too short for a chapter of its own, opens the first one
    assert chapters[1][1].startswith("Dedication For the keeper of the light. It was a long evening")


def test_what_stands_before_the_first_chapter_is_named_after_the_book(tmp_path):
    path = tmp_path / "The Long Evening.txt"
    path.write_text(f"{wrapped('A note on this edition. ' + LONG)}\n\nChapter 1\n\n{wrapped(LONG * 2)}\n\n"
                    f"Chapter 2\n\n{wrapped(LONG * 2)}\n", encoding="utf-8")
    assert [c.title for c in read_book(path).chapters] == ["The Long Evening", "Chapter 1", "Chapter 2"]


def test_an_epub_whose_packed_pages_are_spoilt_says_so(tmp_path):
    path = a_novel(tmp_path)
    with zipfile.ZipFile(path) as archive:
        entry = next(i for i in archive.infolist() if i.filename.endswith("one.xhtml"))
    data = bytearray(path.read_bytes())
    at = entry.header_offset + 30 + len(entry.filename) + 8       # inside its packed bytes
    data[at:at + 24] = bytes(range(200, 224))
    path.write_bytes(bytes(data))
    with pytest.raises(BookError, match="damaged"):
        read_book(path)


def test_the_sample_books_that_the_packaged_program_is_tried_on(tmp_path):
    meta, chapters, folder = story(tmp_path, FIXTURES / "book.epub")
    assert (folder.name, meta["author"], len(chapters)) == ("The_Long_Evening", "Ada Winter", 3)
    # a text file from before UTF-8: its accents must arrive
    meta, chapters, folder = story(tmp_path, FIXTURES / "book_cp1252.txt")
    assert (folder.name, meta["author"], len(chapters)) == ("A_Winter_Abroad", "Ada Winter", 2)
    first = (folder / "ch01.txt").read_text(encoding="utf-8")
    assert "The café on the quay" in first and "Zoë" in first and "£3" in first


@pytest.mark.parametrize("line", [
    "Глава 1", "ГЛАВА XII", "Часть вторая".replace("вторая", "2"), "Chapitre 3", "Chapitre IV : Le départ",
    "Kapitel 7", "3. Kapitel", "II. Teil", "Capítulo 12", "Capitolo 5", "Hoofdstuk 2", "Rozdział 9",
    "Пролог", "Эпилог", "Épilogue", "Vorwort", "Prólogo", "Κεφάλαιο 4",
])
def test_headings_in_other_languages(line):
    assert is_heading(line)


@pytest.mark.parametrize("line", ["3. Mai 1898", "Part of the trouble was this", "Teil der Wahrheit",
                                  "Глава семьи молчал"])
def test_lines_in_other_languages_that_are_no_headings(line):
    assert not is_heading(line)


def test_a_russian_text_from_before_utf8(tmp_path):
    para = ("Вечер был долгий, и никто в доме не мог потом сказать, как он прошёл. "
            "Лампа горела ровно, за окном шёл снег, и письма лежали на столе нераспечатанные. ")
    path = tmp_path / "vecher.txt"
    path.write_bytes(("Title: Зимний вечер\nAuthor: Ада Винтер\n\n\nГлава 1\n\n" + wrapped(para * 3)
                      + "\n\n\nГлава 2\n\n" + wrapped(para * 3) + "\n").encode("cp1251"))
    meta, chapters, folder = story(tmp_path, path)
    assert (meta["title"], meta["author"], len(chapters)) == ("Зимний вечер", "Ада Винтер", 2)
    first = (folder / "ch01.txt").read_text(encoding="utf-8")
    assert first.startswith("{h1}{center}Глава 1\n\nВечер был долгий") and "Title:" not in first
    # its title has no letter a folder's name may have: read again, it is the same folder still,
    # and another such book gets one of its own - which it keeps, too
    assert story(tmp_path, path)[2] == folder
    other = tmp_path / "utro.txt"
    other.write_text("Title: Летнее утро\nAuthor: Ада Винтер\n\n" + wrapped(para * 3) + "\n", encoding="utf-8")
    second = story(tmp_path, other)[2]
    assert second != folder and story(tmp_path, other)[2] == second and story(tmp_path, path)[2] == folder


# ---------------------------------------------------------------------------
# Kindle books
# ---------------------------------------------------------------------------

def make_mobi(path: Path, html: "str | bytes", title: str = "The Long Evening", author: str = "Ada Winter",
              encryption: int = 0, packing: int = 1, more: tuple = (), fields: tuple = (),
              version: int = 6) -> Path:
    """A Kindle book as small as one can be made: a Palm database whose first
    record is the two headers, then the text, then the records in ``more``.
    ``fields`` are numbers for the header: (where, number), a number of a
    record in ``more`` being counted from ``MORE``."""
    text = html.encode("utf-8") if isinstance(html, str) else html
    chunks = [text[i:i + 4096] for i in range(0, len(text), 4096)]
    name, writer = title.encode("utf-8"), author.encode("utf-8")
    exth = b"EXTH" + struct.pack(">LL", 20 + len(writer), 1) + struct.pack(">LL", 100, 8 + len(writer)) + writer
    exth += b"\0" * (-len(exth) % 4)
    header = bytearray(b"\xff" * 0x108)
    header[0:16] = struct.pack(">HHLHHHH", packing, 0, len(text), len(chunks), 4096, encryption, 0)
    header[16:20] = b"MOBI"
    struct.pack_into(">LLLLL", header, 0x14, 0xF8, 2, 65001, 12345, version)
    struct.pack_into(">L", header, 0x50, len(chunks) + 1)             # the first record that is not text
    struct.pack_into(">LL", header, 0x54, 0x108 + len(exth), len(name))
    struct.pack_into(">LLLL", header, 0x5C, 9, 0, 0, 6)               # English
    struct.pack_into(">LLLL", header, 0x70, 0, 0, 0, 0)
    struct.pack_into(">L", header, 0x80, 0x40)                        # "more about the book follows"
    struct.pack_into(">HH", header, 0xF0, 0, 0)
    for where, number in fields:
        struct.pack_into(">L", header, where, number - MORE + len(chunks) + 1 if number >= MORE else number)
    records = [bytes(header) + exth + name + b"\0" * 4, *chunks, *more, b"\xe9\x8e\r\n"]
    at = 78 + 8 * len(records) + 2
    table = b""
    for number, record in enumerate(records):
        table += struct.pack(">LL", at, 2 * number)
        at += len(record)
    path.write_bytes(name[:31].ljust(32, b"\0") + struct.pack(">HHLLLLLL", 0, 0, 0, 0, 0, 0, 0, 0)
                     + b"BOOKMOBI" + struct.pack(">LLH", 1, 0, len(records)) + table + b"\0\0"
                     + b"".join(records))
    return path


MORE = 1 << 20                  # make_mobi: "the first record after the text"


def number_bytes(number: int) -> bytes:
    """A number as an index writes it: seven bits to a byte, the last one marked."""
    out = bytes([number & 0x7F | 0x80])
    while number > 0x7F:
        number >>= 7
        out = bytes([number & 0x7F]) + out
    return out


def make_index(tags: list[tuple[int, int]], entries: list[tuple[bytes, list[int]]],
               texts: tuple = ()) -> tuple[list[bytes], list[int]]:
    """The records of an index: the one that describes it, one of entries and
    one of texts.  ``tags`` are (tag, how many numbers make one of it); every
    entry is a key and its numbers, all tags in order.  Also returns what an
    entry gives as the place of each text."""
    head = bytearray(192)
    head[0:4] = b"INDX"
    struct.pack_into(">L", head, 4, 192)
    struct.pack_into(">LL", head, 24, 1, 65001)
    struct.pack_into(">L", head, 52, 1)
    head += b"TAGX" + struct.pack(">LL", 12 + 4 * (len(tags) + 1), 1)
    for bit, (tag, per) in enumerate(tags):
        head += bytes([tag, per, 1 << bit, 0])
    head += bytes([0, 0, 0, 1])
    record = bytearray(192)
    record[0:4] = b"INDX"
    body, places = b"", []
    for key, numbers in entries:
        places.append(192 + len(body))
        body += bytes([len(key)]) + key + bytes([(1 << len(tags)) - 1])
        body += b"".join(number_bytes(number) for number in numbers)
    struct.pack_into(">LL", record, 20, 192 + len(body), len(entries))
    record += body + b"IDXT" + b"".join(struct.pack(">H", place) for place in places)
    names, at = b"", []
    for text in texts:
        at.append(len(names))
        names += number_bytes(len(text.encode("utf-8"))) + text.encode("utf-8")
    return [bytes(head), bytes(record), names + b"\0"], at


KINDLE_PAGE = (f"<html><head><guide></guide></head><body><h2>Chapter One</h2><p>{LONG}</p>"
               f"<p>{LONG} <i>quietly</i></p><mbp:pagebreak/><h2>Chapter Two</h2><p>Second. {LONG}</p>"
               "</body></html>")


def test_a_kindle_book(tmp_path):
    path = make_mobi(tmp_path / "evening.mobi", KINDLE_PAGE)
    assert kind_of(path) == "kindle"
    meta, chapters, folder = story(tmp_path, path)
    assert (meta["title"], meta["author"], meta["source"]) == ("The Long Evening", "Ada Winter", "kindle")
    assert [row.split("\t")[2] for row in chapters] == ["Chapter One", "Chapter Two"]
    first = (folder / "ch01.txt").read_text(encoding="utf-8")
    assert first.startswith("{h1}{center}Chapter One\n\nIt was a long evening") and "{i}quietly" in first


def test_a_kindle_book_that_is_protected_is_refused_before_anything_is_unpacked(tmp_path):
    path = make_mobi(tmp_path / "bought.azw", KINDLE_PAGE, encryption=2)
    with pytest.raises(ProtectedBookError, match="copy-protected"):
        read_book(path)
    with pytest.raises(ProtectedBookError):
        run_job(Job(label=path.name, file=path), tmp_path / "books", BundleOptions())
    assert not (tmp_path / "books").exists() or not list((tmp_path / "books").iterdir())


@pytest.mark.parametrize("data", [b"\0" * 60 + b"BOOKMOBI", b"\0" * 60 + b"BOOKMOBI" + b"\0" * 200,
                                  b"x" * 60 + b"BOOKMOBI" + b"\0\0\0\0\0\0\0\0\0\x03" + b"\0\0\x10\0" * 9])
def test_a_damaged_kindle_book_says_so(tmp_path, data):
    path = tmp_path / "broken.mobi"
    path.write_bytes(data)
    with pytest.raises(BookError, match="damaged"):
        read_book(path)


def test_an_old_kindle_book_with_a_table_of_contents(tmp_path):
    # one long page; a link names its target by how many bytes into the page it is, and so do the contents
    start = "<html><head><guide></guide></head><body>"
    title = '<p align="center"><font size="6">The Long Evening</font></p><p><a filepos=0000000000>Two</a></p>'
    one = ('<mbp:pagebreak/><p align="center"><font size="5">CHAPTER I.<br/>The Arrival</font></p>'
           f"<p>{LONG}</p>")
    two = f'<mbp:pagebreak/><p align="center">CHAPTER II.</p><p align="center">The Letter</p><p>Second. {LONG}</p>'
    at_one = len((start + title).encode("utf-8")) + len("<mbp:pagebreak/>")
    at_two = len((start + title + one).encode("utf-8")) + len("<mbp:pagebreak/>")
    page = (start + title + one + two + "</body></html>").replace("filepos=0000000000", "filepos=%010d" % at_two)
    index, names = make_index([(1, 1), (3, 1)], [(b"0", [at_one, 0]), (b"1", [at_two, 0])],
                              ("CHAPTER I. The Arrival", "CHAPTER II. The Letter"))
    index[1] = index[1].replace(number_bytes(at_two) + number_bytes(0), number_bytes(at_two) + number_bytes(names[1]))
    path = make_mobi(tmp_path / "evening.mobi", page, more=tuple(index), fields=((0xF4, MORE),))
    work = finish(read_book(path), "evening")
    assert (work.title, work.authors, work.source) == ("The Long Evening", ["Ada Winter"], "kindle")
    # a book that marks no headings repeats each chapter's name as its first lines: once is enough
    assert chapters_of(work) == [("CHAPTER I. The Arrival", LONG.strip()),
                                 ("CHAPTER II. The Letter", "Second. " + LONG.strip())]
    # the link in the page goes to the place the contents name
    from pspjournal import kindle
    made = kindle._unpack(path.read_bytes())
    assert f'<a href="#filepos{at_two}">Two</a>'.encode() in made["book.html"]
    assert f'<a id="filepos{at_two}"></a><p align="center">CHAPTER II.</p>'.encode() in made["book.html"]
    assert f'src="book.html#filepos{at_one}"'.encode() in made["toc.ncx"]


def test_a_kindle_book_in_the_newer_format(tmp_path):
    # pages, each a skeleton with pieces of the text put into it, and a style sheet
    skeleton = b"<html><head><title>x</title></head><body></body></html>"
    inside = skeleton.index(b"</body>")
    first = f'<h2 id="one">Chapter One</h2><p class="q">{LONG}</p>'.encode()
    second = b"<h2>Chapter Two</h2>"
    third = f'<p>Second. {LONG} <a href="kindle:pos:fid:0000:off:0000000000">back</a></p>'.encode()
    style = b"p.q { font-style: italic }"
    page_two = len(skeleton) + len(first)
    text = skeleton + first + skeleton + second + third
    flows = b"FDST" + struct.pack(">LL", 12, 2) + struct.pack(">LLLL", 0, len(text), len(text), len(text) + len(style))
    skeletons, _ = make_index([(1, 1), (6, 2)], [(b"SKEL0000000000", [1, 0, len(skeleton)]),
                                                 (b"SKEL0000000001", [2, page_two, len(skeleton)])])
    pieces, _ = make_index([(6, 2)], [(b"%010d" % inside, [0, len(first)]),
                                      (b"%010d" % (page_two + inside), [0, len(second)]),
                                      (b"%010d" % (page_two + inside + len(second)), [0, len(third)])])
    contents, names = make_index([(3, 1), (6, 2)], [(b"0", [0, 0, 0]), (b"1", [0, 1, 0])],
                                 ("Chapter One", "Chapter Two"))
    contents[1] = contents[1].replace(b"\x011\x03" + number_bytes(0), b"\x011\x03" + number_bytes(names[1]))
    path = make_mobi(tmp_path / "evening.azw3", text + style, version=8,
                     more=(flows, *skeletons, *pieces, *contents),
                     fields=((0xC0, MORE), (0xC4, 2), (0xFC, MORE + 1), (0xF8, MORE + 4), (0xF4, MORE + 7)))
    assert kind_of(path) == "kindle"
    work = finish(read_book(path), "evening")
    assert chapters_of(work) == [("Chapter One", LONG.strip()), ("Chapter Two", "Second. " + LONG.strip() + " back")]
    assert "font-style: italic" in work.skin_css

    from pspjournal import kindle
    made = kindle._unpack(path.read_bytes())
    assert made["page0000.xhtml"] == skeleton[:inside] + first + skeleton[inside:]
    # a link names its target by the piece it is in: that becomes the page and the name of the place
    assert b'<a href="page0000.xhtml#one">back</a>' in made["page0001.xhtml"]
    assert b'src="page0000.xhtml#one"' in made["toc.ncx"]
    place = page_two + inside
    assert b'<h2 id="kindle-%d">Chapter Two</h2>' % place in made["page0001.xhtml"]
    assert b'src="page0001.xhtml#kindle-%d"' % place in made["toc.ncx"]


def test_packed_kindle_text():
    from pspjournal.kindlefile import _text_part, palmdoc

    # as it is; a run that is counted; a space and a letter; a repeat; a repeat of what is still being written
    assert palmdoc(b"plain") == b"plain"
    assert palmdoc(b"\x02\xc3\xa9t\xc3\xa9"[:3] + b"t") == "\u00e9t".encode("utf-8")
    assert palmdoc(b"so\xe1\xe2") == b"so a b"
    assert palmdoc(b"abc\x80\x18") == b"abcabc"
    assert palmdoc(b"a\x80\x0a") == b"aaaaaa"
    assert palmdoc(b"\x80\x18abc") == b"abc"          # (a repeat of nothing is nothing)
    # what follows the text in a record: two entries that end with their sizes, and the rest of a character
    assert _text_part(b"text" + b"\xc3" + b"\x01" + b"xx\x83" + b"y\x82", 0b111) == b"text"
    assert _text_part(b"text", 0) == b"text"


def test_a_kindle_book_with_packed_text(tmp_path):
    packed = KINDLE_PAGE.encode("utf-8").replace(b" quietly", b"\xf1uietly")
    path = make_mobi(tmp_path / "packed.mobi", packed, packing=2)
    meta, chapters, folder = story(tmp_path, path)
    assert [row.split("\t")[2] for row in chapters] == ["Chapter One", "Chapter Two"]
    assert "{i}quietly" in (folder / "ch01.txt").read_text(encoding="utf-8")


def test_a_kindle_book_of_whole_pages_is_no_story(tmp_path):
    path = make_mobi(tmp_path / "replica.azw", b"%MOP" + b"\0" * 64)
    with pytest.raises(BookError, match="whole pages"):
        read_book(path)


def test_a_kindle_book_whose_tables_point_nowhere_is_damaged(tmp_path):
    path = make_mobi(tmp_path / "broken.azw3", KINDLE_PAGE, version=8, fields=((0xFC, 4000), (0xF8, 4001)))
    with pytest.raises(BookError, match="damaged"):
        read_book(path)


# ---------------------------------------------------------------------------
# Word documents
# ---------------------------------------------------------------------------

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def make_docx(path: Path, body: str, title: str = "", author: str = "") -> Path:
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" '
                   'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                   '</Types>')
        z.writestr("_rels/.rels",
                   '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                   'officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/styles.xml",
                   f'<?xml version="1.0"?><w:styles {W}><w:style w:type="paragraph" w:styleId="Heading1">'
                   '<w:name w:val="heading 1"/></w:style></w:styles>')
        z.writestr("word/document.xml", f'<?xml version="1.0"?><w:document {W}><w:body>{body}</w:body></w:document>')
        z.writestr("docProps/core.xml",
                   '<?xml version="1.0"?><cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/'
                   'metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/">'
                   f'<dc:title>{title}</dc:title><dc:creator>{author}</dc:creator></cp:coreProperties>')
    return path


def para(text: str, style: str = "", italic: str = "") -> str:
    props = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    slanted = f'<w:r><w:rPr><w:i/></w:rPr><w:t>{italic}</w:t></w:r>' if italic else ""
    return f'<w:p>{props}<w:r><w:t xml:space="preserve">{text}</w:t></w:r>{slanted}</w:p>'


def test_a_word_document(tmp_path):
    path = make_docx(tmp_path / "draft.docx",
                     para("Chapter One", "Heading1") + para(LONG) + para(LONG, italic="quietly")
                     + para("Chapter Two", "Heading1") + para("Second. " + LONG),
                     title="The Long Evening", author="Ada Winter")
    assert kind_of(path) == "docx"
    meta, chapters, folder = story(tmp_path, path)
    assert (meta["title"], meta["author"], meta["source"]) == ("The Long Evening", "Ada Winter", "docx")
    assert [row.split("\t")[2] for row in chapters] == ["Chapter One", "Chapter Two"]
    assert "{i}quietly" in (folder / "ch01.txt").read_text(encoding="utf-8")


def test_a_word_document_that_says_nothing_of_itself_is_named_after_its_file(tmp_path):
    path = make_docx(tmp_path / "My Story.docx", para(LONG), author="Microsoft Office User")
    work = read_book(path)
    assert (work.title, work.authors, len(work.chapters)) == ("My Story", ["Unknown author"], 1)


def test_a_damaged_word_document_says_so(tmp_path):
    path = tmp_path / "broken.docx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", "<w:document")
    with pytest.raises(BookError, match="damaged"):
        read_book(path)
