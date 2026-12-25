# Part of PSP-Journal Pro. Copyright (C) 2026 Mahir Hassan. Licensed under GPL-3.0-or-later (see LICENSE).
"""Raven Suite Pro on each system: where the entitlement is, and the machine ID."""

import json
from pathlib import Path

from pspjournal_pro import entitlement as pro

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
    assert not pro.comics_allowed()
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
