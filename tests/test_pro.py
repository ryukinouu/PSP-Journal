"""Raven Suite Pro: the signature check and the entitlement, and catalogs
being kept for supporters."""

import json
import time

import pytest

from conftest import FIXTURES
from pspjournal import pipeline, pro
from pspjournal.bundle import BundleOptions
from pspjournal.pipeline import Job, ProRequiredError, run_job

# RFC 8032's first test key: its secret half is published, so it signs the
# test entitlements below (made with Node's crypto, not with this code).
TEST_KEY = bytes.fromhex("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
DEVICE = "62e10c51b6b992a5c34262b43a2dd77d"                      # device_id("11111111-2222-3333-4444-555555555555")
ISSUED, EXPIRES = 1800000000, 1802592000

VALID = '{"payload":"eyJ2IjoxLCJ0aWVyIjoicHJvIiwiZmVhdHVyZXMiOlsicHJvamVjdC51cHNjYWxpbmciLCJwcm9qZWN0LmZyYW1lLWdlbmVyYXRpb24iLCJyZWFkLmNhdGFsb2dzIl0sImRldmljZSI6IjYyZTEwYzUxYjZiOTkyYTVjMzQyNjJiNDNhMmRkNzdkIiwiaXNzdWVkIjoxODAwMDAwMDAwLCJleHBpcmVzIjoxODAyNTkyMDAwfQ","signature":"oYs8s9yCPriTRsA9auCg9OE5c5J6-P4FRnY3OoJRr51Yk10tWCl8B4DRn3RzAt8sbBIdy6PUjVr_UVeK7OQGAg"}'
OTHER_DEVICE = '{"payload":"eyJ2IjoxLCJ0aWVyIjoicHJvIiwiZmVhdHVyZXMiOlsicHJvamVjdC51cHNjYWxpbmciLCJwcm9qZWN0LmZyYW1lLWdlbmVyYXRpb24iLCJyZWFkLmNhdGFsb2dzIl0sImRldmljZSI6IjAwMTEyMjMzNDQ1NTY2Nzc4ODk5YWFiYmNjZGRlZWZmIiwiaXNzdWVkIjoxODAwMDAwMDAwLCJleHBpcmVzIjoxODAyNTkyMDAwfQ","signature":"sPdFwJyEoJ0SX_Wh9QtG12YFLJ4HlRHZG6TQpQohlUiHtjS70Hv2OttvC40PmNbqCKlsjOwTkTYXJQTsAw2cCA"}'
ONE_FEATURE = '{"payload":"eyJ2IjoxLCJ0aWVyIjoicHJvIiwiZmVhdHVyZXMiOlsicmVhZC5jYXRhbG9ncyJdLCJkZXZpY2UiOiI2MmUxMGM1MWI2Yjk5MmE1YzM0MjYyYjQzYTJkZDc3ZCIsImlzc3VlZCI6MTgwMDAwMDAwMCwiZXhwaXJlcyI6MTgwMjU5MjAwMH0","signature":"4m6Y_nbZLWqVvewezfx5FcdbA8PkdmclVopLQGl_vXXSFAJx9HHjIMrLlQWcuQicHq4g_ers5Xt2S0kp01yDBg"}'
VERSION_2 = '{"payload":"eyJ2IjoyLCJ0aWVyIjoicHJvIiwiZmVhdHVyZXMiOlsicHJvamVjdC51cHNjYWxpbmciLCJwcm9qZWN0LmZyYW1lLWdlbmVyYXRpb24iLCJyZWFkLmNhdGFsb2dzIl0sImRldmljZSI6IjYyZTEwYzUxYjZiOTkyYTVjMzQyNjJiNDNhMmRkNzdkIiwiaXNzdWVkIjoxODAwMDAwMDAwLCJleHBpcmVzIjoxODAyNTkyMDAwfQ","signature":"5Xl3bcHdcEF0tPN4G54o2jSdWIPFL03xZpyLE3w2RpngDG1rnG4A1Uzr3_Z0KQkL7zsiWi6aV2ZaSFQCGuS2DA"}'
SPACED = '{"payload":"ewogICJleHBpcmVzIjogMTgwMjU5MjAwMCwgImlzc3VlZCI6IDE4MDAwMDAwMDAsCiAgImV4dHJhIjogeyJhIjogWzEsIDIsIHsiYiI6IG51bGx9XSwgImMiOiAieFwieSJ9LAogICJkZXZpY2UiOiAiNjJlMTBjNTFiNmI5OTJhNWMzNDI2MmI0M2EyZGQ3N2QiLCAiZmVhdHVyZXMiOiBbICJwcm9qZWN0LnVwc2NhbGluZyIgXSwgInRpZXIiOiAicHJvIiwgInYiOiAxIH0","signature":"Q8Z_RupQYNpvco4p7BtuWOn_HTGQA76BecYdVUgpYXxCc58Eg4l2qmLYA350TG7VME9oTUHZqp--Mp-z5_qGBA"}'          # keys in another order, spaces, an unknown key; upscaling only

RFC1_SIG = bytes.fromhex("e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b")
RFC2_SIG = bytes.fromhex("1b79abc415a34efe5915b4c1b53d2435e731b3c92d0ba440de29cab2999fa885bd0eb3c71dfd8df6fbecf8c0ef403e8902dec8e2abd00ab9b04b1df027929609")


def test_ed25519_rfc_8032_vectors():
    assert pro.ed25519_verify(TEST_KEY, b"", RFC1_SIG)
    assert pro.ed25519_verify(TEST_KEY, bytes([0x72]), RFC2_SIG)
    assert not pro.ed25519_verify(TEST_KEY, bytes([0x72]), RFC1_SIG)
    assert not pro.ed25519_verify(TEST_KEY, b"x", RFC1_SIG)
    assert not pro.ed25519_verify(pro.PUBLIC_KEY, b"", RFC1_SIG)
    # every bit of the signature and of the key matters
    for i in range(0, 64 * 8, 37):
        bad = bytearray(RFC1_SIG)
        bad[i // 8] ^= 1 << (i % 8)
        assert not pro.ed25519_verify(TEST_KEY, b"", bytes(bad))
    for i in range(0, 32 * 8, 29):
        bad = bytearray(TEST_KEY)
        bad[i // 8] ^= 1 << (i % 8)
        assert not pro.ed25519_verify(bytes(bad), b"", RFC1_SIG)
    # S at or above the group order is not accepted (no second signature for the same message)
    s = int.from_bytes(RFC1_SIG[32:], "little") + pro._L
    assert s < 2 ** 256
    assert not pro.ed25519_verify(TEST_KEY, b"", RFC1_SIG[:32] + s.to_bytes(32, "little"))
    assert not pro.ed25519_verify(TEST_KEY, b"", RFC1_SIG[:63])
    assert not pro.ed25519_verify(TEST_KEY[:31], b"", RFC1_SIG)


def test_device_id():
    assert pro.device_id("11111111-2222-3333-4444-555555555555") == DEVICE
    assert pro.device_id("11111111-2222-3333-4444-555555555555".upper()) == DEVICE
    assert len(pro.device_id("anything")) == 32


def check(text, now=ISSUED + 100, device=DEVICE):
    return pro.check_entitlement(text, device, now, TEST_KEY)


def test_a_good_entitlement():
    e = check(VALID)
    assert e.valid and e.why == "ok"
    assert e.has(pro.CATALOGS) and e.has("project.upscaling")
    assert not e.has("something.else")
    assert (e.issued, e.expires) == (ISSUED, EXPIRES)
    only = check(ONE_FEATURE)
    assert only.has(pro.CATALOGS) and not only.has("project.upscaling")
    spaced = check(SPACED)
    assert spaced.valid and spaced.has("project.upscaling") and not spaced.has(pro.CATALOGS)


def test_what_is_not_accepted():
    assert check(OTHER_DEVICE).why == "other-device"
    assert check(VALID, device="0" * 32).why == "other-device"
    assert check(VERSION_2).why == "malformed"
    assert pro.check_entitlement(VALID, DEVICE, ISSUED + 100, pro.PUBLIC_KEY).why == "bad-signature"
    assert not check(OTHER_DEVICE).has(pro.CATALOGS)
    # its time
    assert check(VALID, now=EXPIRES - 1).valid
    assert check(VALID, now=EXPIRES).why == "expired"
    assert check(VALID, now=ISSUED - pro.CLOCK_SLACK).valid
    assert check(VALID, now=ISSUED - pro.CLOCK_SLACK - 1).why == "not-yet"
    # rubbish
    for text in ["", "{}", "[]", "null", "{", '"x"', '{"payload": 1, "signature": 2}',
                 '{"payload": "", "signature": ""}', "\x00" * 50, "{" * 5000]:
        assert not check(text).valid, text
    outer = json.loads(VALID)
    swapped = json.dumps({"payload": outer["payload"], "signature": json.loads(OTHER_DEVICE)["signature"]})
    assert check(swapped).why == "bad-signature"
    padded = json.dumps({"payload": outer["payload"] + "==", "signature": outer["signature"]})
    assert check(padded).why == "malformed"


def test_any_change_to_the_file_is_noticed():
    outer = json.loads(VALID)
    for key in ("payload", "signature"):
        value = outer[key]
        for i in range(0, len(value), 3):
            other = "A" if value[i] != "A" else "B"
            changed = dict(outer, **{key: value[:i] + other + value[i + 1:]})
            assert not check(json.dumps(changed)).valid, (key, i)


def test_the_check_is_quick():
    start = time.perf_counter()
    check(VALID)
    assert time.perf_counter() - start < 1.0


def test_this_computer(monkeypatch, tmp_path):
    monkeypatch.setattr(pro, "user_config_dir", lambda *args, **kwargs: tmp_path)
    monkeypatch.setattr(pro, "_machine_id", lambda: "11111111-2222-3333-4444-555555555555")
    monkeypatch.setattr(pro, "PUBLIC_KEY", TEST_KEY)
    monkeypatch.setattr(pro.time, "time", lambda: ISSUED + 100)
    assert not pro.catalogs_allowed()
    assert "Supporters switch it on in Raven Suite" in pro.pro_message()
    folder = tmp_path / "Raven Suite"
    folder.mkdir()
    (folder / "entitlement.json").write_text(VALID, encoding="utf-8")
    assert pro.catalogs_allowed()
    (folder / "entitlement.json").write_text(SPACED, encoding="utf-8")     # Pro, but not for catalogs
    assert not pro.catalogs_allowed()
    assert "could not be confirmed" in pro.pro_message()
    (folder / "entitlement.json").write_text(VALID, encoding="utf-8")
    monkeypatch.setattr(pro.time, "time", lambda: EXPIRES + 1)
    assert not pro.catalogs_allowed()
    assert "so Pro is paused" in pro.pro_message()
    monkeypatch.setattr(pro, "_machine_id", lambda: None)              # no machine ID to be had
    assert not pro.catalogs_allowed()


class NoNetwork:
    def __getattr__(self, name):
        raise AssertionError("nothing may be fetched for a catalog without Pro")


def test_no_catalog_without_pro(monkeypatch, tmp_path):
    monkeypatch.setattr(pipeline, "catalogs_allowed", lambda: False)
    monkeypatch.setattr(pipeline, "pro_message", lambda: "Catalogs are part of Raven Suite Pro.")
    link = Job("catalog", listing="https://archiveofourown.org/tags/Fluff/works")
    with pytest.raises(ProRequiredError, match="Raven Suite Pro"):
        run_job(link, tmp_path, BundleOptions(), fetcher=NoNetwork())
    with pytest.raises(ProRequiredError):
        run_job(Job("file", file=FIXTURES / "listing_bookmarks.html"), tmp_path, BundleOptions())
    assert not (tmp_path / "catalog").exists()
    # stories are for everyone
    story = run_job(Job("file", file=FIXTURES / "download.html"), tmp_path, BundleOptions())
    assert story.chapters >= 1
