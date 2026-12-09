"""What differs between Windows, macOS and Linux: where the PSP's memory stick
is found, where settings and Raven Suite's entitlement are kept, the
machine's ID, and the display the window opens on.

Every system's rules are tried on every system: mount points, home folders
and machine IDs are stand-ins in a temporary folder, and nothing real is
read or written.
"""

import json
import os
import sys
from pathlib import Path

import pytest

import psp_journal
from pspjournal import display, library, paths, pro
from pspjournal.library import psp_connected, read_requests, reader_installed, resolve_books_dir


def stick(root: Path, psp: str = "PSP", game: str = "GAME") -> Path:
    """A memory stick (or what passes for one) at ``root``."""
    (root / psp / game).mkdir(parents=True)
    return root


def mount_line(device: str, where: Path, kind: str) -> str:
    """A line of /proc/mounts, which writes a space as \\040 and a backslash as \\134."""
    point = str(where).replace("\\", "\\134").replace(" ", "\\040")
    return f"{device} {point} {kind} rw,nosuid,nodev,relatime 0 0\n"


# -- finding the memory stick ---------------------------------------------------------

def test_linux_finds_sticks_where_desktops_mount_them_and_in_the_mount_table(tmp_path):
    top = tmp_path / "root"
    found = [stick(top / "media" / "alice" / "7E4C-1A2B"),
             stick(top / "run" / "media" / "alice" / "PSP", "psp", "game"),
             stick(top / "mnt" / "d")]
    (top / "media" / "alice" / "USB DISK").mkdir()                   # a stick, but not a PSP's
    elsewhere = stick(tmp_path / "elsewhere" / "NO NAME")            # mounted where it was told
    ext4 = stick(tmp_path / "backup")                                # a copy on a hard disk
    (top / "proc").mkdir()
    (top / "proc" / "mounts").write_text(
        "proc /proc proc rw 0 0\n"
        + mount_line("/dev/sdb1", found[0], "vfat")                   # (listed twice: found once)
        + mount_line("/dev/sdc1", elsewhere, "vfat")
        + mount_line("/dev/sda2", ext4, "ext4"), encoding="utf-8")

    roots = library._volume_roots("linux", top, "alice")
    assert library._sticks(roots) == found + [elsewhere]
    # for someone else, /media itself is still looked through
    assert top / "media" / "alice" in library._volume_roots("linux", top, "bob")


def test_macos_finds_sticks_in_volumes(tmp_path):
    top = tmp_path / "root"
    psp = stick(top / "Volumes" / "Untitled")
    (top / "Volumes" / "Macintosh HD").mkdir()
    stick(top / "media" / "alice" / "PSP")                           # not where a Mac mounts things
    assert library._sticks(library._volume_roots("darwin", top, "alice")) == [psp]


def test_no_volumes_at_all(tmp_path):
    for system in ("linux", "darwin"):
        assert library._volume_roots(system, tmp_path / "nothing", "alice") == []


def test_mount_table_names_with_spaces_and_other_file_systems():
    table = ("/dev/sdb1 /media/alice/NO\\040NAME vfat rw 0 0\n"
             "/dev/sdc1 /run/media/alice/CARD exfat rw 0 0\n"
             "/dev/sdd1 /mnt/back\\134slash fuseblk rw 0 0\n"
             "server:/share /mnt/nfs nfs4 rw 0 0\n"
             "broken line\n")
    assert library._stick_mounts(table) == [Path("/media/alice/NO NAME"), Path("/run/media/alice/CARD"),
                                            Path("/mnt/back\\slash")]


@pytest.mark.skipif(sys.platform != "win32", reason="drive letters")
def test_windows_looks_at_drive_letters():
    roots = library._volume_roots("win32")
    assert all(len(str(root)) == 3 and str(root).endswith(":\\") for root in roots)
    assert Path("C:\\") not in roots


# -- names on a stick whose case differs ------------------------------------------------

def test_the_books_folder_is_found_whatever_the_case_of_its_names(tmp_path):
    root = stick(tmp_path / "stick", "psp", "game")
    books = root / "psp" / "game" / "pspjournal" / "BOOKS"
    books.mkdir(parents=True)
    (books.parent / "EBOOT.pbp").write_bytes(b"\0PBP")
    (books.parent / "REQUESTS.TXT").write_text("61971136\tBellflower\n", encoding="utf-8")
    for chosen in (root, root / "psp", root / "psp" / "game", books.parent):
        found = resolve_books_dir(chosen)
        assert found.is_dir() and os.path.samefile(found, books), chosen
    found = resolve_books_dir(root)
    assert psp_connected(found)
    assert reader_installed(found)
    assert [r.work_id for r in read_requests(found)] == ["61971136"]


def test_folders_that_are_not_there_are_spelt_as_the_psp_spells_them(tmp_path):
    root = stick(tmp_path / "stick", "psp", "game")
    found = resolve_books_dir(root)
    assert found.name == "books" and found.parent.name == "PSPJournal"
    assert os.path.samefile(found.parents[1], root / "psp" / "game")
    assert psp_connected(found)
    found.mkdir(parents=True)
    assert resolve_books_dir(root).is_dir()


def test_an_old_reader_folder_is_found_whatever_its_case(tmp_path):
    root = stick(tmp_path / "stick")
    (root / "PSP" / "GAME" / "ao3reader" / "books").mkdir(parents=True)
    found = resolve_books_dir(root)
    assert os.path.samefile(found, root / "PSP" / "GAME" / "ao3reader" / "books")


# -- settings ----------------------------------------------------------------------------

HOME = Path("/home/alice")


def test_config_folder_on_each_system():
    assert paths.user_config_dir("win32", {"APPDATA": "C:\\Users\\a\\AppData\\Roaming"}, HOME) == \
        Path("C:\\Users\\a\\AppData\\Roaming")
    assert paths.user_config_dir("win32", {}, HOME) is None
    assert paths.user_config_dir("darwin", {"XDG_CONFIG_HOME": "/xdg"}, HOME) == \
        HOME / "Library" / "Application Support"
    assert paths.user_config_dir("linux", {"XDG_CONFIG_HOME": "/xdg"}, HOME) == Path("/xdg")
    for unusable in ({}, {"XDG_CONFIG_HOME": ""}, {"XDG_CONFIG_HOME": "relative/config"}):
        assert paths.user_config_dir("linux", unusable, HOME) == HOME / ".config"


def test_settings_folder_on_this_system(monkeypatch, tmp_path):
    home = tmp_path / "home"
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(home))
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    expected = {"win32": tmp_path / "appdata",
                "darwin": home / "Library" / "Application Support"}.get(sys.platform, tmp_path / "xdg")
    assert paths.settings_dir() == expected / "PSP-Journal"


def test_preferences_are_copied_from_before_the_rename_on_every_system(monkeypatch, tmp_path):
    # AO3-PSP also ran from the source on macOS and Linux, under its old name
    monkeypatch.setattr(paths, "user_config_dir", lambda *args, **kwargs: tmp_path)
    (tmp_path / "AO3PSP").mkdir()
    (tmp_path / "AO3PSP" / "settings.json").write_text("{}", encoding="utf-8")
    assert (paths.settings_dir() / "settings.json").is_file()


def test_documents_named_by_the_desktop(tmp_path):
    home, config = tmp_path / "home", tmp_path / "config"
    config.mkdir()
    assert paths._xdg_documents(home, config) is None                 # no user-dirs.dirs
    dirs = config / "user-dirs.dirs"
    dirs.write_text('# written by xdg-user-dirs-update\nXDG_DESKTOP_DIR="$HOME/Schreibtisch"\n'
                    'XDG_DOCUMENTS_DIR="$HOME/Dokumente"\n', encoding="utf-8")
    assert paths._xdg_documents(home, config) == home / "Dokumente"
    dirs.write_text('XDG_DOCUMENTS_DIR="/data/docs"\n', encoding="utf-8")
    assert paths._xdg_documents(home, config) == Path("/data/docs")
    dirs.write_text('XDG_DOCUMENTS_DIR="$HOME"\n', encoding="utf-8")
    assert paths._xdg_documents(home, config) == home


# -- Raven Suite Pro: the entitlement's place, the machine ID ------------------------------

def test_entitlement_on_each_system(monkeypatch, tmp_path):
    home = tmp_path / "home"
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(home))
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("XDG_CONFIG_HOME", "/xdg")
    file = Path("Raven Suite") / "entitlement.json"
    assert pro.entitlement_path("win32") == tmp_path / "appdata" / file
    assert pro.entitlement_path("darwin") == home / "Library" / "Application Support" / file
    assert pro.entitlement_path("linux") == Path("/xdg") / file
    monkeypatch.setenv("XDG_CONFIG_HOME", "")
    assert pro.entitlement_path("linux") == home / ".config" / file
    monkeypatch.delenv("APPDATA")
    assert pro.entitlement_path("win32") is None


def test_device_ids_of_the_contract():
    # raven-suite: docs/entitlement.md, "The device ID"
    assert pro.device_id("6F9619FF-8B86-D011-B42D-00C04FC964FF") == "92d26586c9f8f9c5341f81bee32914f6"
    assert pro.device_id("b08dfa6083e7567a1921a715000001fb") == "3792f1131b82015fdd3da045a919050b"
    assert pro.device_id("A5F4C9B2-3D6E-4F70-8A12-B3C4D5E6F708") == "988e10489a9c89c0e2c203959148dde3"
    assert pro.device_id(" b08dfa6083e7567a1921a715000001fb\n") == "3792f1131b82015fdd3da045a919050b"


def test_linux_machine_id(tmp_path):
    etc, dbus = tmp_path / "etc" / "machine-id", tmp_path / "var" / "lib" / "dbus" / "machine-id"
    assert pro._machine_id("linux", tmp_path) is None                 # neither: no Pro, no crash
    dbus.parent.mkdir(parents=True)
    dbus.write_text("0123456789abcdef0123456789abcdef\n", encoding="ascii")
    assert pro._machine_id("linux", tmp_path) == "0123456789abcdef0123456789abcdef"
    etc.parent.mkdir()
    etc.write_text("", encoding="ascii")                              # empty: the other one counts
    assert pro._machine_id("linux", tmp_path) == "0123456789abcdef0123456789abcdef"
    etc.write_text("b08dfa6083e7567a1921a715000001fb\n", encoding="ascii")
    assert pro._machine_id("linux", tmp_path) == "b08dfa6083e7567a1921a715000001fb"
    assert pro.device_id(pro._machine_id("linux", tmp_path)) == "3792f1131b82015fdd3da045a919050b"


IOREG = """+-o Mac14,2  <class IOPlatformExpertDevice, id 0x100000110, registered, matched, active, busy 0 (0 ms), retain 30>
    {
      "IOPolledInterface" = "AppleARMWatchdogTimerHibernateHandler is not serializable"
      "IOPlatformSerialNumber" = "C02ABCDEFGH1"
      "IOPlatformUUID" = "A5F4C9B2-3D6E-4F70-8A12-B3C4D5E6F708"
      "model" = <"Mac14,2">
    }
"""


def test_macos_machine_id():
    machine = pro._machine_id("darwin", ioreg=lambda: IOREG)
    assert machine == "A5F4C9B2-3D6E-4F70-8A12-B3C4D5E6F708"
    assert pro.device_id(machine) == "988e10489a9c89c0e2c203959148dde3"
    assert pro._machine_id("darwin", ioreg=lambda: "") is None        # ioreg could not be run
    assert pro._machine_id("darwin", ioreg=lambda: '"IOPlatformUUID" = ""') is None


def test_this_systems_machine_id_can_be_asked_for():
    found = pro._machine_id()
    assert found is None or (found == found.strip() and found)


def test_without_a_machine_id_there_is_no_pro(monkeypatch, tmp_path):
    monkeypatch.setattr(pro, "user_config_dir", lambda *args, **kwargs: tmp_path)
    monkeypatch.setattr(pro, "_machine_id", lambda: None)
    (tmp_path / "Raven Suite").mkdir()
    (tmp_path / "Raven Suite" / "entitlement.json").write_text(SAMPLE, encoding="utf-8")
    assert not pro.catalogs_allowed()
    assert "Supporters switch it on in Raven Suite" in pro.pro_message()


# raven-suite: docs/entitlement.md, "A sample to test a reader with"
SAMPLE_KEY = bytes.fromhex("ea4a6c63e29c520abef5507b132ec5f9954776aebebe7b92421eea691446d22c")
SAMPLE = json.dumps({
    "payload": "eyJ2IjoxLCJ0aWVyIjoicHJvIiwiZmVhdHVyZXMiOlsicHJvamVjdC51cHNjYWxpbmciLCJwcm9qZWN0LmZyYW1lLWdlbmVyYXRpb24iLCJyZWFkLmNhdGFsb2dzIl0sImRldmljZSI6IjkyZDI2NTg2YzlmOGY5YzUzNDFmODFiZWUzMjkxNGY2IiwiaXNzdWVkIjoxNzk2ODE3NjAwLCJleHBpcmVzIjoxNzk5NDA5NjAwfQ",
    "signature": "v07jNZWeYTkVU9DpPloDjtBM2P5mkFcZktmyq82-HfwDt22A_tbSYUL5e_lwQOWCMn4FrtUPMIbDwkUd3gO-AA",
})


def test_the_contracts_sample_entitlement():
    device = pro.device_id("6F9619FF-8B86-D011-B42D-00C04FC964FF")
    good = pro.check_entitlement(SAMPLE, device, 1796817600 + 3600, SAMPLE_KEY)
    assert good.valid and good.has(pro.CATALOGS) and good.has("project.upscaling")
    assert pro.check_entitlement(SAMPLE, device, 1799409600, SAMPLE_KEY).why == "expired"
    assert pro.check_entitlement(SAMPLE, device, 1796731200, SAMPLE_KEY).valid
    assert pro.check_entitlement(SAMPLE, device, 1796731199, SAMPLE_KEY).why == "not-yet"
    assert pro.check_entitlement(SAMPLE, "3792f1131b82015fdd3da045a919050b", 1796817600,
                                 SAMPLE_KEY).why == "other-device"
    assert pro.check_entitlement(SAMPLE, device, 1796817600, pro.PUBLIC_KEY).why == "bad-signature"


# -- the display -------------------------------------------------------------------------

def test_when_there_is_no_display():
    assert display.missing({}, "win32") is None
    assert display.missing({}, "darwin") is None
    assert display.missing({"DISPLAY": ":0"}, "linux") is None
    assert display.missing({"DISPLAY": ":0", "WAYLAND_DISPLAY": "wayland-0"}, "linux") is None
    assert display.missing({}, "linux") == "DISPLAY is not set"
    assert "XWayland" in display.missing({"WAYLAND_DISPLAY": "wayland-0"}, "linux")
    assert display.missing({"DISPLAY": ""}, "freebsd14") == "DISPLAY is not set"


def test_what_is_said_without_a_display():
    text = display.message("DISPLAY is not set", "PSP-Journal-linux-x86_64")
    assert "(DISPLAY is not set)" in text
    assert "XWayland" in text and "GNOME" in text and "KDE Plasma" in text
    assert "PSP-Journal-linux-x86_64 LINK --send-to" in text
    assert "PSP-Journal-linux-x86_64 --help" in text


def test_the_window_is_not_opened_without_a_display(monkeypatch, capsys):
    monkeypatch.setattr(display, "missing", lambda *args, **kwargs: "DISPLAY is not set")
    assert psp_journal.main([]) == 2
    err = capsys.readouterr().err
    assert "XWayland" in err and "--send-to" in err and "Traceback" not in err


@pytest.mark.parametrize("resources, environ, scale", [
    ("", {}, 1.0),
    ("Xft.dpi:\t96\n", {}, 1.0),
    ("Xft.antialias:\t1\nXft.dpi:\t192\nXft.hinting:\t1\n", {}, 2.0),
    ("Xft.dpi: 120", {}, 1.25),
    ("Xft.dpi:\t144\n", {"GDK_SCALE": "3"}, 1.5),               # the desktop's word comes first
    ("", {"GDK_SCALE": "2"}, 2.0),
    ("", {"QT_SCALE_FACTOR": "1.5"}, 1.5),
    ("", {"GDK_SCALE": "two"}, 1.0),
    ("Xft.dpi:\t9600\n", {}, 1.0),
    ("Xft.dpi:\t0\n", {}, 1.0),
    ("", {"GDK_SCALE": "nan"}, 1.0),
    ("*Xft.dpi:\t192\n", {}, 2.0),
])
def test_desktop_scale(resources, environ, scale):
    assert display.desktop_scale(resources, environ) == scale


def test_xft_dpi():
    assert display.xft_dpi("Xft.antialias:\t1\nXft.dpi:\t192\n") == 192
    assert display.xft_dpi("Xft.dpi: 120.5") == 120.5
    assert display.xft_dpi("") is None
    assert display.xft_dpi("Xft.dpi:\t9600\n") is None             # (the window would be huge)
    assert display.xft_dpi("Xft.dpi:\tlots\n") is None

