import os
import sys

import pytest

import psp_journal
from pspjournal import console, paths


def test_from_a_checkout_everything_stays_in_the_checkout():
    assert not paths.FROZEN
    assert (paths.CHECKOUT / "psp_journal.py").is_file()
    assert paths.default_library() == paths.CHECKOUT / "output"
    assert paths.downloads_root() == paths.CHECKOUT


def test_the_packaged_program_keeps_nothing_beside_its_code(monkeypatch, tmp_path):
    # packaged, CHECKOUT is a temporary folder that is deleted on exit
    monkeypatch.setattr(paths, "FROZEN", True)
    monkeypatch.setattr(paths, "documents_dir", lambda: tmp_path / "Documents")
    monkeypatch.setattr(paths, "settings_dir", lambda: tmp_path / "settings")
    assert paths.default_library() == tmp_path / "Documents" / "PSP-Journal"
    assert paths.downloads_root() == tmp_path / "settings"
    for folder in (paths.default_library(), paths.downloads_root()):
        assert folder != paths.CHECKOUT and paths.CHECKOUT not in folder.parents


def test_a_library_from_before_the_rename_stays_where_it_is(monkeypatch, tmp_path):
    documents = tmp_path / "Documents"
    monkeypatch.setattr(paths, "FROZEN", True)
    monkeypatch.setattr(paths, "documents_dir", lambda: documents)
    (documents / "AO3 Stories").mkdir(parents=True)
    assert paths.default_library() == documents / "AO3 Stories"
    (documents / "PSP-Journal").mkdir()
    assert paths.default_library() == documents / "PSP-Journal"


def test_preferences_from_before_the_rename_are_copied_once(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "_settings_base", lambda: tmp_path)
    old = tmp_path / "AO3PSP"
    (old / "dist" / "latest").mkdir(parents=True)
    (old / "settings.json").write_text('{"psp_target": "E:/"}', encoding="utf-8")
    (old / "dist" / "latest" / "EBOOT.PBP").write_bytes(b"\0PBP")

    folder = paths.settings_dir()
    assert folder == tmp_path / "PSP-Journal"
    assert (folder / "settings.json").read_text(encoding="utf-8") == '{"psp_target": "E:/"}'
    assert (folder / "dist" / "latest" / "EBOOT.PBP").read_bytes() == b"\0PBP"
    assert (old / "settings.json").is_file()                    # the old folder is left alone

    # only the first time: what has been changed since is not overwritten
    (folder / "settings.json").write_text("{}", encoding="utf-8")
    assert (paths.settings_dir() / "settings.json").read_text(encoding="utf-8") == "{}"


def test_without_old_preferences_nothing_is_made(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "_settings_base", lambda: tmp_path)
    assert paths.settings_dir() == tmp_path / "PSP-Journal"
    assert not (tmp_path / "PSP-Journal").exists()


def test_user_folders():
    assert paths.documents_dir().is_dir()
    assert paths.settings_dir().name == "PSP-Journal"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows keeps preferences under %APPDATA%")
def test_settings_dir_follows_appdata(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert paths.settings_dir() == tmp_path / "PSP-Journal"


def test_icon_is_an_ico_file():
    assert paths.ICON.read_bytes()[:4] == b"\0\0\1\0"


def test_borrow_console_leaves_a_normal_python_alone():
    before = (sys.stdout, sys.stderr)
    console.borrow_console()
    assert (sys.stdout, sys.stderr) == before


@pytest.mark.skipif(sys.platform != "win32", reason="uses the Windows process list")
def test_parent_of():
    assert console._parent_of(os.getpid()) == os.getppid()
    assert console._parent_of(0xFFFFFFF0) == 0          # no such process


def test_command_line_converts_a_saved_file(tmp_path, capsys):
    saved = paths.CHECKOUT / "tests" / "fixtures" / "download.html"
    assert psp_journal.main([str(saved), "-o", str(tmp_path)]) == 0
    assert (tmp_path / "The_Lighthouse_Letters" / "meta.txt").is_file()
    assert "The_Lighthouse_Letters" in capsys.readouterr().out
