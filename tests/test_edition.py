"""What this version says about the Pro version's work, and how the two
versions of the reader are told apart."""

import zipfile

import pytest

from conftest import FIXTURES
from pspjournal import __version__, edition, library
from pspjournal.ao3 import AO3Error
from pspjournal.bundle import BundleOptions
from pspjournal.pipeline import Job, ProRequiredError, parse_inputs, run_job


@pytest.fixture(autouse=True)
def this_version(monkeypatch):
    """(So that these hold in a tree that has the Pro version's package too.)"""
    monkeypatch.setattr(edition, "PRO", False)


class NoNetwork:
    def __getattr__(self, name):
        raise AssertionError("nothing may be fetched for a catalog that is not made")


def test_a_page_that_lists_works_is_the_pro_versions(tmp_path):
    job, = parse_inputs("https://archiveofourown.org/tags/Fluff/works")
    assert job.listing is None and job.work_id is None
    assert "Catalogs" in job.error and "come with Raven Suite Pro" in job.error and edition.HOW in job.error
    with pytest.raises(AO3Error, match="Raven Suite Pro"):
        run_job(job, tmp_path, BundleOptions(), fetcher=NoNetwork())
    # (a job that names a listing all the same is answered before anything is fetched)
    with pytest.raises(ProRequiredError, match="Catalogs come with Raven Suite Pro"):
        run_job(Job("catalog", listing="https://archiveofourown.org/tags/Fluff/works"), tmp_path,
                BundleOptions(), fetcher=NoNetwork())
    # a saved page that lists works is no story, and says what makes a catalog of it
    for name in ("listing_bookmarks.html", "listing_tag.html"):
        with pytest.raises(ProRequiredError, match="Catalogs come with Raven Suite Pro"):
            run_job(Job("file", file=FIXTURES / name), tmp_path, BundleOptions())
    # (a saved story, and what AO3 shows in place of one, are read as before)
    assert run_job(Job("file", file=FIXTURES / "site_oneshot.html"), tmp_path, BundleOptions()).chapters == 1
    with pytest.raises(AO3Error, match="adult"):
        run_job(Job("file", file=FIXTURES / "adult_interstitial.html"), tmp_path, BundleOptions())
    assert not (tmp_path / library.CATALOG_FOLDER).exists()


def test_a_comic_is_the_pro_versions_and_nothing_is_made(tmp_path):
    cbz = tmp_path / "Volume 1.cbz"
    with zipfile.ZipFile(cbz, "w") as archive:
        for name in ("001.jpg", "002.jpg"):
            archive.writestr(name, b"\xff\xd8\xff\xe0" + b"\0" * 64)
    folder = tmp_path / "My Webtoon"
    folder.mkdir()
    (folder / "001.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    for comic in (cbz, folder):
        with pytest.raises(ProRequiredError, match="Manga and webtoons come with Raven Suite Pro"):
            run_job(Job(label=comic.name, file=comic), tmp_path / "out", BundleOptions())
    assert not (tmp_path / "out").exists()
    # a book is read as ever
    book = tmp_path / "b.txt"
    book.write_text("Chapter 1\n\n" + "It was a long evening. " * 40 + "\n", encoding="utf-8")
    assert run_job(Job(label="b.txt", file=book), tmp_path / "out", BundleOptions()).chapters == 1


def test_the_two_versions_of_the_reader_are_told_apart(tmp_path):
    def eboot(name, mark):
        path = tmp_path / name / "EBOOT.PBP"
        path.parent.mkdir()
        path.write_bytes(library.PBP_MAGIC + b"\0" * 60 + mark + b"\0" * 20)
        return path

    this, pro = eboot("a", b"PSP-Journal 2.1.0\0"), eboot("b", b"PSP-Journal 2.1.0 Pro\0")
    assert library.reader_version(this) == (2, 1, 0) and not library.reader_is_pro(this)
    assert library.reader_version(pro) == (2, 1, 0) and library.reader_is_pro(pro)
    old = eboot("c", b"AO3 Reader 1.3.0\0")
    assert library.reader_version(old) == (1, 3, 0) and not library.reader_is_pro(old)
    assert library.reader_version(tmp_path / "none") is None and not library.reader_is_pro(tmp_path / "none")


def test_the_version_says_which_it_is():
    assert edition.VERSION in (__version__, __version__ + " Pro")
    assert edition.comes_with_pro("Catalogs") == "Catalogs come with Raven Suite Pro. " + edition.HOW
