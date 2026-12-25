# Part of PSP-Journal Pro. Copyright (C) 2026 Mahir Hassan. Licensed under GPL-3.0-or-later (see LICENSE).
"""Raven Suite Pro: are comics switched on for this computer?

Manga and webtoons are part of Raven Suite Pro, the thank-you for people who
support the project.  A supporter enters their key once in Raven Suite (the hub that
installs PSP-Journal); Raven Suite then keeps a small signed file,
``entitlement.json``, that names this computer and the features and is good
for 30 days.  Here that file is only read and its signature checked: nothing
is sent anywhere.  It is in the folder ``Raven Suite`` of this account's
configuration folder (:func:`pspjournal.paths.user_config_dir`):

    Windows  %APPDATA%\\Raven Suite\\entitlement.json
    macOS    ~/Library/Application Support/Raven Suite/entitlement.json
    Linux    $XDG_CONFIG_HOME/Raven Suite/entitlement.json  (~/.config/...)

The file::

    {"payload": "<base64url of the payload's UTF-8 bytes>",
     "signature": "<base64url of the Ed25519 signature over exactly those bytes>"}

and the payload::

    {"v": 1, "tier": "pro", "features": ["read.catalogs", ...],
     "device": "<32 lowercase hex>", "issued": <Unix s>, "expires": <Unix s>}

``device`` is the first 16 bytes, in hex, of SHA-256 over
``raven-suite-device:`` and the machine's ID in lower case, without the
white space around it: Windows' MachineGuid, the Mac's IOPlatformUUID, or
Linux's ``/etc/machine-id``.  Without one, Pro is not available here.

The contract is raven-suite's docs/entitlement.md.

The signature check is Ed25519 (RFC 8032) in plain Python: one check takes
a few hundredths of a second, and needs no library that would have to be
packed into the program.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from pspjournal.paths import user_config_dir

__all__ = ["CATALOGS", "COMICS", "Entitlement", "check_entitlement",
           "comics_allowed", "device_id", "ed25519_verify", "entitlement_path", "pro_message"]

CATALOGS = "read.catalogs"
COMICS = "read.comics"

#: The licence service's public key.  Only the service can sign.
PUBLIC_KEY = bytes.fromhex("51987208fe2204cf9e38ab04a2edda24d7e1df63ea1e1c254e83727a2728effe")

#: Clocks may be off by this much before "issued in the future" counts.
CLOCK_SLACK = 24 * 60 * 60


# -- Ed25519 signature check (RFC 8032, section 5.1.7) --------------------------

_P = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_D = -121665 * pow(121666, _P - 2, _P) % _P
_SQRT_M1 = pow(2, (_P - 1) // 4, _P)


def _add(a, b):
    """Points in extended coordinates (X, Y, Z, T); the formula is complete."""
    x1, y1, z1, t1 = a
    x2, y2, z2, t2 = b
    pa = (y1 - x1) * (y2 - x2) % _P
    pb = (y1 + x1) * (y2 + x2) % _P
    pc = t1 * 2 * _D * t2 % _P
    pd = z1 * 2 * z2 % _P
    e, f, g, h = pb - pa, pd - pc, pd + pc, pb + pa
    return (e * f % _P, g * h % _P, f * g % _P, e * h % _P)


def _mul(s: int, point):
    result = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            result = _add(result, point)
        point = _add(point, point)
        s >>= 1
    return result


def _equal(a, b) -> bool:
    return ((a[0] * b[2] - b[0] * a[2]) % _P == 0 and
            (a[1] * b[2] - b[1] * a[2]) % _P == 0)


def _x_of(y: int, sign: int) -> Optional[int]:
    if y >= _P:
        return None
    x2 = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P != 0:
        x = x * _SQRT_M1 % _P
    if (x * x - x2) % _P != 0:
        return None
    if (x & 1) != sign:
        x = _P - x
    return x


def _point(data: bytes):
    y = int.from_bytes(data, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    x = _x_of(y, sign)
    return None if x is None else (x, y, 1, x * y % _P)


_G_Y = 4 * pow(5, _P - 2, _P) % _P
_G = (_x_of(_G_Y, 0), _G_Y, 1, _x_of(_G_Y, 0) * _G_Y % _P)


def ed25519_verify(public_key: bytes, message: bytes, signature: bytes) -> bool:
    """True if ``signature`` is ``public_key``'s signature of ``message``."""
    if len(public_key) != 32 or len(signature) != 64:
        return False
    a = _point(public_key)
    r = _point(signature[:32])
    s = int.from_bytes(signature[32:], "little")
    if a is None or r is None or s >= _L:
        return False
    h = int.from_bytes(hashlib.sha512(signature[:32] + public_key + message).digest(), "little") % _L
    return _equal(_mul(s, _G), _add(r, _mul(h, a)))


# -- the entitlement ---------------------------------------------------------------

@dataclass
class Entitlement:
    why: str                            # "ok", or why not: "missing", "malformed",
                                        # "bad-signature", "other-device", "expired", "not-yet"
    features: list[str] = field(default_factory=list)
    issued: int = 0
    expires: int = 0

    @property
    def valid(self) -> bool:
        return self.why == "ok"

    def has(self, feature: str) -> bool:
        return self.valid and feature in self.features


def _b64url(text: object) -> Optional[bytes]:
    if not isinstance(text, str) or not text or len(text) > 8192 or "=" in text:
        return None
    if any(c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_" for c in text):
        return None
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (binascii.Error, ValueError):
        return None


def _whole(value: object) -> Optional[int]:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def check_entitlement(file_text: str, device: str, now: int,
                      public_key: bytes = PUBLIC_KEY) -> Entitlement:
    """Check the text of entitlement.json for this ``device`` at time ``now``."""
    try:
        outer = json.loads(file_text)
    except (ValueError, TypeError, RecursionError):
        return Entitlement("malformed")
    if not isinstance(outer, dict):
        return Entitlement("malformed")
    payload, signature = _b64url(outer.get("payload")), _b64url(outer.get("signature"))
    if payload is None or signature is None or len(signature) != 64:
        return Entitlement("malformed")
    if not ed25519_verify(public_key, payload, signature):
        return Entitlement("bad-signature")
    try:
        body = json.loads(payload.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError):
        return Entitlement("malformed")
    if not isinstance(body, dict):
        return Entitlement("malformed")
    features = body.get("features")
    issued, expires = _whole(body.get("issued")), _whole(body.get("expires"))
    if (body.get("v") != 1 or not isinstance(body.get("device"), str) or issued is None or expires is None
            or not isinstance(features, list) or not all(isinstance(f, str) for f in features)):
        return Entitlement("malformed")
    result = Entitlement("ok", list(features), issued, expires)
    if body["device"] != device:
        result.why = "other-device"
    elif expires <= now:
        result.why = "expired"
    elif issued > now + CLOCK_SLACK:
        result.why = "not-yet"
    return result


def device_id(machine_id: str) -> str:
    """This computer's name in an entitlement, from its machine ID."""
    text = "raven-suite-device:" + machine_id.strip().lower()
    return hashlib.sha256(text.encode("utf-8")).digest()[:16].hex()


def _windows_machine_guid() -> Optional[str]:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", 0,
                            winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            value, kind = winreg.QueryValueEx(key, "MachineGuid")
    except OSError:
        return None
    return value if kind == winreg.REG_SZ and isinstance(value, str) and value else None


_PLATFORM_UUID = re.compile(r'"IOPlatformUUID"\s*=\s*"([^"]*)"')


def _ioreg() -> str:
    """What ``ioreg -rd1 -c IOPlatformExpertDevice`` prints, or "" if it cannot be run."""
    import subprocess

    tool = "/usr/sbin/ioreg" if os.path.exists("/usr/sbin/ioreg") else "ioreg"
    try:
        done = subprocess.run([tool, "-rd1", "-c", "IOPlatformExpertDevice"], capture_output=True,
                              timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout.decode("utf-8", "replace")


def _read_id(path: Path) -> str:
    try:
        with open(path, "rb") as f:
            return f.read(4096).decode("utf-8", "replace").strip()
    except OSError:
        return ""


def _machine_id(system: str = sys.platform, top: Path = Path("/"),
                ioreg: Callable[[], str] = _ioreg) -> Optional[str]:
    """This computer's machine ID, or None if it has none that can be read.

    Windows: the MachineGuid in the registry.  macOS: the IOPlatformUUID,
    as ``ioreg`` prints it.  Linux: ``/etc/machine-id``, or
    ``/var/lib/dbus/machine-id`` when that is missing or empty.  ``top``
    stands for ``/``, for tests.
    """
    if system == "win32":
        value = _windows_machine_guid() or ""
    elif system == "darwin":
        found = _PLATFORM_UUID.search(ioreg())
        value = found.group(1) if found else ""
    else:
        value = _read_id(top / "etc" / "machine-id") or _read_id(top / "var" / "lib" / "dbus" / "machine-id")
    return value.strip() or None


def entitlement_path(system: str = sys.platform) -> Optional[Path]:
    """Where Raven Suite keeps this computer's entitlement (None: nowhere to look)."""
    base = user_config_dir(system)
    return base / "Raven Suite" / "entitlement.json" if base is not None else None


def _this_computer() -> Entitlement:
    path, guid = entitlement_path(), _machine_id()
    if path is None or guid is None:
        return Entitlement("missing")
    try:
        with open(path, "rb") as f:
            raw = f.read(16384)
    except OSError:
        return Entitlement("missing")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return Entitlement("malformed")
    return check_entitlement(text, device_id(guid), int(time.time()), PUBLIC_KEY)


def comics_allowed() -> bool:
    """True if this computer's Raven Suite Pro includes manga and webtoons.

    The licence service names every Pro feature of the suite in what it
    signs, so a file from before this one had a name of its own, which names
    catalogs, is Pro all the same."""
    found = _this_computer()
    return found.has(COMICS) or found.has(CATALOGS)


def pro_message(what: str = "Manga and webtoons") -> str:
    """What to tell someone who asked for a comic (or for ``what``) without
    Pro on this computer."""
    found = _this_computer()
    start = (f"{what} are part of Raven Suite Pro, the thank-you for people who support the "
             "project. ")
    if found.why == "expired":
        return start + ("Raven Suite has not been able to check this computer's licence key for 30 "
                        "days, so Pro is paused: open Raven Suite once while the computer is online, "
                        "then try again.")
    if found.why != "missing" and not (found.has(CATALOGS) or found.has(COMICS)):
        return start + ("Raven Suite's Pro on this computer could not be confirmed: open Raven Suite, "
                        "look at its Pro page, then try again.")
    return start + ("Supporters switch it on in Raven Suite, the app that installs PSP-Journal: open its "
                    "Pro page and enter the key. Stories and books work as always without it. "
                    "More at raven-suite.com")
