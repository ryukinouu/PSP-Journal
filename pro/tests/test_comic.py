# Part of PSP-Journal Pro. Copyright (C) 2026 Mahir Hassan. Licensed under GPL-3.0-or-later (see LICENSE).
"""Comics: CBZ files and folders of pictures, made ready for the PSP's screen."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from pspjournal.ao3 import AO3Error
from pspjournal.bundle import BundleOptions, read_meta
from pspjournal_pro.comic import ComicError, natural_key, open_comic
from pspjournal_pro.comicpack import (FLAG_RIGHT_TO_LEFT, FLAG_STRIP_ONLY, MARK_COVER, MARK_FIRST,
                                  MARK_SECOND, PAGE_GAP, PIECE_H, PIECE_W, VERTICAL_GAP, ComicOptions,
                                  decide_reading, read_chapter_file, write_comic)
from pspjournal.ebook import kind_of
from pspjournal.library import delete_story, resolve_books_dir, send_comic, survey
from pspjournal.pipeline import Job, ProRequiredError, run_job


def picture(width: int, height: int, shade: int = 200, kind: str = "JPEG", colour=None, mode="L") -> bytes:
    """A page: one shade all over (or one colour), which says which page it is."""
    image = Image.new("RGB", (width, height), colour) if colour else Image.new(mode, (width, height), shade)
    out = io.BytesIO()
    image.save(out, kind, **({"quality": 92} if kind == "JPEG" else {}))
    return out.getvalue()


def make_cbz(path: Path, files: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return path


def comic_info(**said: str) -> bytes:
    body = "".join(f"<{key}>{value}</{key}>" for key, value in said.items())
    return f'<?xml version="1.0"?><ComicInfo>{body}</ComicInfo>'.encode("utf-8")


def convert(tmp_path: Path, file: Path, **options):
    """Through the whole pipeline: the result, the folder's meta and its chapter rows."""
    result = run_job(Job(label=file.name, file=file), tmp_path / "out", BundleOptions(),
                     comic_options=ComicOptions(**options))
    lines = (result.path / "meta.txt").read_text(encoding="utf-8").split("\n")
    rows = [line.split("\t") for line in lines[lines.index("[chapters]") + 1:] if line]
    return result, read_meta(result.path), rows


def chapter(folder: Path, file: str = "c001.pjc") -> dict:
    return read_chapter_file((folder / file).read_bytes())


def shade_of(jpeg: bytes, box=None) -> int:
    """The middle shade of a piece (or of a part of it)."""
    image = Image.open(io.BytesIO(jpeg)).convert("L")
    if box:
        image = image.crop(box)
    return image.resize((1, 1), Image.BOX).getpixel((0, 0))


def strip_shades(parts: dict) -> list[int]:
    """The shade in the middle of each page, read from the pieces at full width."""
    pieces = [Image.open(io.BytesIO(data)).convert("L") for data in parts["full"]]
    shades = []
    for y, height, *_ in parts["pages"]:
        middle = y + height // 2
        shades.append(pieces[middle // PIECE_H].getpixel((PIECE_W // 2, middle % PIECE_H)))
    return shades


def upright_shades(parts: dict) -> list[int]:
    """The same from the pieces for vertical reading.  Those lie turned: a
    piece's first row is its right-hand edge, the page's left edge its top."""
    pieces = [Image.open(io.BytesIO(data)).convert("L") for data in parts["vertical"]]
    shades = []
    for y, height in parts["upright"]:
        middle = y + height // 2
        piece = pieces[middle // PIECE_W]
        shades.append(piece.getpixel((piece.width - 1 - middle % PIECE_W, PIECE_H // 2)))
    return shades


# ---------------------------------------------------------------------------

def test_names_sort_the_way_people_count():
    names = ["10.jpg", "2.jpg", "1.jpg", "Chapter 12/001.png", "Chapter 2/010.png", "Chapter 2/9.png"]
    assert sorted(names, key=natural_key) == ["1.jpg", "2.jpg", "10.jpg", "Chapter 2/9.png",
                                              "Chapter 2/010.png", "Chapter 12/001.png"]


def test_a_cbz_of_manga_pages(tmp_path):
    cbz = make_cbz(tmp_path / "My_Manga v01.cbz", {
        "10.jpg": picture(700, 1000, 60), "2.jpg": picture(700, 1000, 120), "1.jpg": picture(700, 1000, 220),
        "__MACOSX/._1.jpg": b"junk", "Thumbs.db": b"junk", "notes.txt": b"hello"})
    assert kind_of(cbz) == "comic"
    result, meta, rows = convert(tmp_path, cbz)
    assert result.path == tmp_path / "out" / "comics" / "My_Manga_v01"
    assert (meta["format"], meta["kind"], meta["title"], meta["reading"]) == ("2", "comic", "My Manga v01", "rtl")
    assert (meta["pages"], meta["chapters"], rows) == ("3", "1", [["c001.pjc", "3", ""]])
    assert (result.path / "about.txt").read_text(encoding="utf-8").startswith("{h1}{center}My Manga v01")

    parts = chapter(result.path)
    assert parts["flags"] == FLAG_RIGHT_TO_LEFT
    # full width: each page 480 wide, a thin gap between two, cut every 272 rows
    high = round(1000 * PIECE_W / 700)
    assert [(y, h) for y, h, *_ in parts["pages"]] == [(0, high), (high + PAGE_GAP, high),
                                                       (2 * (high + PAGE_GAP), high)]
    assert parts["full_height"] == 3 * high + 2 * PAGE_GAP
    sizes = [Image.open(io.BytesIO(data)).size for data in parts["full"]]
    assert all(size == (PIECE_W, PIECE_H) for size in sizes[:-1]) and sizes[-1][0] == PIECE_W
    assert sum(height for _, height in sizes) == parts["full_height"]
    assert [round(s / 10) for s in strip_shades(parts)] == [22, 12, 6]          # 1, 2, 10: in that order
    # vertical reading, the PSP held sideways: each page 272 wide, cut every
    # 480 rows, and every piece turned to lie as the screen does then
    tall = round(1000 * PIECE_H / 700)
    assert parts["upright"] == [(0, tall), (tall + VERTICAL_GAP, tall), (2 * (tall + VERTICAL_GAP), tall)]
    assert parts["vertical_height"] == 3 * tall + 2 * VERTICAL_GAP
    sizes = [Image.open(io.BytesIO(data)).size for data in parts["vertical"]]
    assert all(size == (PIECE_W, PIECE_H) for size in sizes[:-1]) and sizes[-1][1] == PIECE_H
    assert sum(width for width, _ in sizes) == parts["vertical_height"]
    assert [round(s / 10) for s in upright_shades(parts)] == [22, 12, 6]
    # the whole pages, for two side by side: as high as the screen
    assert [(w, h) for _, _, w, h, _ in parts["pages"]] == [(190, 272)] * 3
    assert [Image.open(io.BytesIO(data)).size for data in parts["whole"]] == [(190, 272)] * 3
    assert [marks for *_, marks in parts["pages"]] == [MARK_COVER, 0, 0]
    # what the PSP decodes quickest: plain JPEG, and grey where the page is
    for data in parts["vertical"] + parts["full"] + parts["whole"]:
        image = Image.open(io.BytesIO(data))
        assert image.format == "JPEG" and not image.info.get("progressive") and image.mode == "L"


def test_vertical_reading_is_turned_for_the_psp_held_with_its_left_end_down(tmp_path):
    # a page that fills the sideways screen: black along its top, grey down its left side
    page = Image.new("L", (544, 960), 255)
    page.paste(128, (0, 0, 60, 960))
    page.paste(0, (0, 0, 544, 100))
    out = io.BytesIO()
    page.save(out, "PNG")
    parts = chapter(convert(tmp_path, make_cbz(tmp_path / "t.cbz", {"1.png": out.getvalue()}), trim=False)[0].path)
    assert parts["upright"] == [(0, 480)] and len(parts["vertical"]) == 1
    piece = Image.open(io.BytesIO(parts["vertical"][0])).convert("L")
    assert piece.size == (PIECE_W, PIECE_H)
    # held so, the right-hand end of the screen is up and its top edge is on the left
    assert piece.getpixel((470, 136)) < 20              # the top of the page
    assert piece.getpixel((10, 136)) > 235              # its foot
    assert 108 < piece.getpixel((240, 8)) < 148         # its left side
    assert piece.getpixel((240, 264)) > 235             # its right side


def test_colour_pages_stay_in_colour(tmp_path):
    cbz = make_cbz(tmp_path / "c.cbz", {"1.png": picture(600, 900, kind="PNG", colour=(200, 40, 40)),
                                         "2.png": picture(600, 900, 128, kind="PNG")})
    parts = chapter(convert(tmp_path, cbz)[0].path)
    assert Image.open(io.BytesIO(parts["whole"][0])).mode == "RGB"
    assert Image.open(io.BytesIO(parts["whole"][1])).mode == "L"
    for name in ("vertical", "full"):
        red, green, _ = Image.open(io.BytesIO(parts[name][0])).convert("RGB").getpixel((240, 100))
        assert red > 150 and green < 90


def test_a_webtoon_is_one_strip(tmp_path):
    cbz = make_cbz(tmp_path / "Episode 1.zip", {f"{n:03d}.jpg": picture(800, 3000, 40 * n) for n in range(1, 5)})
    result, meta, rows = convert(tmp_path, cbz)
    assert (meta["reading"], rows) == ("down", [["c001.pjc", "4", ""]])
    parts = chapter(result.path)
    assert parts["flags"] == FLAG_STRIP_ONLY and parts["whole"] == []
    assert [(y, h) for y, h, *_ in parts["pages"]] == [(0, 1800), (1800, 1800), (3600, 1800), (5400, 1800)]
    assert parts["full_height"] == 7200 and len(parts["full"]) == 27           # no gaps: nothing parts the pictures
    assert [round(s / 10) for s in strip_shades(parts)] == [4, 8, 12, 16]
    assert parts["upright"] == [(0, 1020), (1020, 1020), (2040, 1020), (3060, 1020)]
    assert parts["vertical_height"] == 4080 and len(parts["vertical"]) == 9     # (the last one half as long)
    assert [round(s / 10) for s in upright_shades(parts)] == [4, 8, 12, 16]


def test_what_is_asked_for_goes_before_what_the_pictures_look_like(tmp_path):
    cbz = make_cbz(tmp_path / "tall.cbz", {f"{n}.jpg": picture(400, 1200) for n in range(3)})
    assert convert(tmp_path, cbz)[1]["reading"] == "down"
    assert convert(tmp_path, cbz, reading="ltr")[1]["reading"] == "ltr"
    assert chapter(convert(tmp_path, cbz, reading="ltr")[0].path)["flags"] == 0


def two_pages(left: int, right: int) -> bytes:
    image = Image.new("L", (1400, 1000), left)
    image.paste(right, (700, 0, 1400, 1000))
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


@pytest.mark.parametrize("reading, order", [("rtl", [20, 5, 10, 20]), ("ltr", [20, 10, 5, 20])])
def test_a_picture_of_two_facing_pages_becomes_the_two_in_reading_order(tmp_path, reading, order):
    cbz = make_cbz(tmp_path / "s.cbz", {"1.png": picture(700, 1000, 200, "PNG"), "2.png": two_pages(100, 50),
                                         "3.png": picture(700, 1000, 200, "PNG")})
    parts = chapter(convert(tmp_path, cbz, reading=reading, trim=False)[0].path)
    assert [round(s / 10) for s in strip_shades(parts)] == order
    assert [round(s / 10) for s in upright_shades(parts)] == order
    assert [marks for *_, marks in parts["pages"]] == [MARK_COVER, MARK_FIRST, MARK_SECOND, 0]
    assert convert(tmp_path, cbz, reading=reading, trim=False)[1]["pages"] == "4"


def test_a_book_of_wide_pages_is_not_cut_in_two(tmp_path):
    cbz = make_cbz(tmp_path / "wide.cbz", {f"{n}.jpg": picture(1400, 1000, 90) for n in range(4)})
    parts = chapter(convert(tmp_path, cbz)[0].path)
    assert len(parts["pages"]) == 4 and all(marks in (0, MARK_COVER) for *_, marks in parts["pages"])
    assert [(w, h) for _, _, w, h, _ in parts["pages"]] == [(381, 272)] * 4


def test_blank_margins_are_trimmed_but_never_by_more_than_a_tenth(tmp_path):
    page = Image.new("L", (1000, 1400), 255)
    page.paste(30, (300, 60, 700, 1340))                # ink: wide margins left and right, thin ones above and below
    out = io.BytesIO()
    page.save(out, "PNG")
    cbz = make_cbz(tmp_path / "m.cbz", {"1.png": out.getvalue()})
    trimmed = chapter(convert(tmp_path, cbz)[0].path)["pages"][0]
    # 100 off each side (a tenth, though 300 are blank), 60 off the top and the bottom
    assert trimmed[1] == round(1280 * PIECE_W / 800)
    untouched = chapter(convert(tmp_path, cbz, trim=False)[0].path)["pages"][0]
    assert untouched[1] == round(1400 * PIECE_W / 1000)


def test_what_comicinfo_says(tmp_path):
    cbz = make_cbz(tmp_path / "x.cbz", {
        "p1.jpg": picture(700, 1000), "p2.jpg": picture(700, 1000),
        "ComicInfo.xml": comic_info(Series="The Long Evening", Title="A Knock at the Door", Number="3",
                                    Writer="Ada Winter, B. Other", Penciller="Ada Winter",
                                    Summary="It rains.", Manga="YesAndRightToLeft")})
    comic = open_comic(cbz)
    try:
        assert (comic.title, comic.series, comic.reading) == ("The Long Evening", True, "rtl")
        assert comic.authors == ["Ada Winter", "B. Other"]
        assert [(c.title, c.number, len(c.pages)) for c in comic.chapters] == [("A Knock at the Door", "3", 2)]
        assert decide_reading(comic) == "rtl" and decide_reading(comic, "ltr") == "ltr"
    finally:
        comic.close()
    result, meta, rows = convert(tmp_path, cbz)
    assert (meta["title"], meta["author"], meta["summary"]) == ("The Long Evening", "Ada Winter, B. Other", "It rains.")
    assert rows == [["c001.pjc", "2", "A Knock at the Door"]]
    assert "It rains." in (result.path / "about.txt").read_text(encoding="utf-8")


def test_chapters_of_one_series_added_one_by_one_join_the_same_comic(tmp_path):
    def part(number: int, pages: int) -> Path:
        files = {f"{n}.jpg": picture(700, 1000) for n in range(pages)}
        files["ComicInfo.xml"] = comic_info(Series="The Long Evening", Number=str(number))
        return make_cbz(tmp_path / f"le-{number}.cbz", files)

    first, _, _ = convert(tmp_path, part(2, 2))
    again, meta, rows = convert(tmp_path, part(10, 3))
    assert again.path == first.path and again.updated_existing and (again.chapters, again.added) == (2, 1)
    assert rows == [["c001.pjc", "2", "Chapter 2"], ["c002.pjc", "3", "Chapter 10"]]
    # an earlier one that comes later takes its place in the order; one that comes again is renewed
    _, meta, rows = convert(tmp_path, part(1, 1))
    assert rows == [["c003.pjc", "1", "Chapter 1"], ["c001.pjc", "2", "Chapter 2"], ["c002.pjc", "3", "Chapter 10"]]
    _, meta, rows = convert(tmp_path, part(2, 4))
    assert rows[1] == ["c001.pjc", "4", "Chapter 2"] and meta["pages"] == "8" and meta["chapters"] == "3"
    assert sorted(p.name for p in first.path.iterdir()) == ["about.txt", "c001.pjc", "c002.pjc", "c003.pjc", "meta.txt"]


def test_a_file_that_names_no_series_is_renewed_whole(tmp_path):
    cbz = make_cbz(tmp_path / "One Shot.cbz", {"a/1.jpg": picture(700, 1000), "b/1.jpg": picture(700, 1000),
                                                "b/2.jpg": picture(700, 1000)})
    first, _, rows = convert(tmp_path, cbz)
    assert rows == [["c001.pjc", "1", "a"], ["c002.pjc", "2", "b"]]
    cbz = make_cbz(tmp_path / "One Shot.cbz", {"1.jpg": picture(700, 1000)})
    second, _, rows = convert(tmp_path, cbz)
    assert second.path == first.path and second.updated_existing and rows == [["c001.pjc", "1", ""]]
    assert not (first.path / "c002.pjc").exists()


def test_a_folder_of_chapters(tmp_path):
    series = tmp_path / "Night_Train"
    (series / "Chapter 10").mkdir(parents=True)
    (series / "Chapter 2").mkdir()
    (series / "Chapter 10" / "1.png").write_bytes(picture(700, 1000, kind="PNG"))
    for n in (1, 2):
        (series / "Chapter 2" / f"{n}.webp").write_bytes(picture(700, 1000, kind="WEBP"))
    make_cbz(series / "Chapter 3.cbz", {"x.jpg": picture(700, 1000),
                                         "ComicInfo.xml": comic_info(Title="The Bridge", Manga="YesAndRightToLeft")})
    (series / "notes.txt").write_text("not a page")
    result, meta, rows = convert(tmp_path, series)
    assert (meta["title"], meta["source"], meta["reading"]) == ("Night Train", "folder", "rtl")
    assert rows == [["c001.pjc", "2", "Chapter 2"], ["c002.pjc", "1", "The Bridge"], ["c003.pjc", "1", "Chapter 10"]]


def test_a_folder_of_pictures_is_one_chapter_and_a_folder_of_none_is_refused(tmp_path):
    pages = tmp_path / "Loose pages"
    pages.mkdir()
    for n in (1, 2, 3):
        (pages / f"page {n}.jpg").write_bytes(picture(700, 1000))
    assert convert(tmp_path, pages)[2] == [["c001.pjc", "3", ""]]
    empty = tmp_path / "Papers"
    empty.mkdir()
    (empty / "letter.txt").write_text("hello")
    with pytest.raises(AO3Error, match="No pictures"):
        run_job(Job(label="Papers", file=empty), tmp_path / "out", BundleOptions())


def test_a_picture_that_cannot_be_read_is_left_out_and_said(tmp_path):
    cbz = make_cbz(tmp_path / "d.cbz", {"1.jpg": picture(700, 1000), "2.jpg": b"\xff\xd8\xff this is no picture",
                                         "3.jpg": picture(700, 1000)})
    result, meta, _ = convert(tmp_path, cbz)
    assert meta["pages"] == "2" and len(result.warnings) == 1 and "page 2 was left out" in result.warnings[0]
    cbz = make_cbz(tmp_path / "all.cbz", {"1.jpg": b"\xff\xd8\xff no", "2.png": b"\x89PNG no"})
    with pytest.raises(ComicError, match="could be read"):
        run_job(Job(label="all.cbz", file=cbz), tmp_path / "out", BundleOptions())


def test_pictures_of_every_usual_kind(tmp_path):
    see_through = Image.new("RGBA", (600, 900), (0, 0, 0, 0))
    out = io.BytesIO()
    see_through.save(out, "PNG")
    palette = Image.new("P", (600, 900), 3)
    gif = io.BytesIO()
    palette.save(gif, "GIF")
    cbz = make_cbz(tmp_path / "k.cbz", {"1.png": out.getvalue(), "2.gif": gif.getvalue(),
                                         "3.bmp": picture(600, 900, 90, "BMP"),
                                         "4.webp": picture(600, 900, 90, "WEBP"),
                                         "5.png": picture(600, 900, 1, "PNG", mode="1")})
    parts = chapter(convert(tmp_path, cbz, trim=False)[0].path)
    assert len(parts["pages"]) == 5
    assert strip_shades(parts)[0] > 245                  # what was see-through is paper, not ink


def test_a_zip_cannot_write_outside_the_comics_folder(tmp_path):
    cbz = make_cbz(tmp_path / "sneaky.cbz", {"../../evil.jpg": picture(700, 1000),
                                              "/abs/1.jpg": picture(700, 1000)})
    result, _, rows = convert(tmp_path, cbz)
    made = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file())
    assert made == ["out/comics/sneaky/about.txt", "out/comics/sneaky/c001.pjc", "out/comics/sneaky/c002.pjc",
                    "out/comics/sneaky/meta.txt", "sneaky.cbz"]
    assert sorted(title for _, _, title in rows) == ["", "abs"]


def test_archives_that_are_not_read_say_what_to_do(tmp_path):
    rar = tmp_path / "old.cbr"
    rar.write_bytes(b"Rar!\x1a\x07\x01\x00" + b"\0" * 64)
    with pytest.raises(AO3Error, match="CBZ"):
        run_job(Job(label="old.cbr", file=rar), tmp_path / "out", BundleOptions())
    broken = tmp_path / "broken.cbz"
    broken.write_bytes(make_cbz(tmp_path / "ok.cbz", {f"{n}.jpg": picture(300, 400) for n in range(4)})
                       .read_bytes()[:-40])
    with pytest.raises(AO3Error):
        run_job(Job(label="broken.cbz", file=broken), tmp_path / "out", BundleOptions())


def test_without_raven_suite_pro_a_comic_is_refused_before_anything_is_made(tmp_path, monkeypatch):
    from pspjournal_pro import jobs
    monkeypatch.setattr(jobs, "comics_allowed", lambda: False)
    cbz = make_cbz(tmp_path / "m.cbz", {"1.jpg": picture(700, 1000)})
    with pytest.raises(ProRequiredError, match="Manga and webtoons are part of Raven Suite Pro"):
        run_job(Job(label="m.cbz", file=cbz), tmp_path / "out", BundleOptions())
    assert not (tmp_path / "out").exists()
    # ... and a book is still free
    book = tmp_path / "b.txt"
    book.write_text("Chapter 1\n\n" + "It was a long evening. " * 40 + "\n", encoding="utf-8")
    assert run_job(Job(label="b.txt", file=book), tmp_path / "out", BundleOptions()).chapters == 1


def test_pro_for_comics_is_the_same_pro_as_for_catalogs(monkeypatch):
    from pspjournal_pro import entitlement as pro
    for features, allowed in ((["read.comics"], True), (["read.catalogs"], True), (["project.upscaling"], False)):
        monkeypatch.setattr(pro, "_this_computer", lambda features=features: pro.Entitlement("ok", features))
        assert pro.comics_allowed() is allowed
    monkeypatch.setattr(pro, "_this_computer", lambda: pro.Entitlement("missing"))
    assert not pro.comics_allowed() and pro.pro_message("Manga and webtoons").startswith("Manga and webtoons are")


def test_a_comic_on_the_psp_is_listed_beside_the_stories_and_removed_from_there(tmp_path):
    books = resolve_books_dir(tmp_path / "stick")
    books.mkdir(parents=True)
    cbz = make_cbz(tmp_path / "My Manga.cbz", {f"{n}.jpg": picture(700, 1000, 90) for n in range(3)})
    result = run_job(Job(label=cbz.name, file=cbz), books, BundleOptions(), catalog_root=books.parent)
    assert result.path == books.parent / "comics" / "My_Manga"

    shelf = survey(books, [])
    assert shelf.connected and shelf.stories == []
    assert [(c.title, c.comic, c.chapters, c.pages, c.reading) for c in shelf.comics] == [
        ("My Manga", True, 1, 3, "rtl")]

    # copied to another memory stick (the command line's -o with --send-to): the
    # comic's files, and not the bookmark the first PSP made in it
    (result.path / "save.dat").write_bytes(b"a bookmark")
    other = resolve_books_dir(tmp_path / "other")
    other.mkdir(parents=True)
    sent = send_comic(result.path, other)
    assert sent == other.parent / "comics" / "My_Manga"
    assert sorted(p.name for p in sent.iterdir()) == ["about.txt", "c001.pjc", "meta.txt"]
    assert (sent / "c001.pjc").read_bytes() == (result.path / "c001.pjc").read_bytes()
    assert [c.title for c in survey(other, []).comics] == ["My Manga"]

    delete_story(shelf.comics[0].path)
    assert survey(books, []).comics == [] and not result.path.exists()
