# -*- mode: python ; coding: utf-8 -*-
#
# PyInstaller recipe for the downloader as a program that needs no Python:
#
#     pip install -r requirements-dev.txt
#     pyinstaller psp_journal.spec
#
#     Windows  ->  dist/PSP-Journal.exe                one file
#     Linux    ->  dist/PSP-Journal-linux-x86_64       one file (named after the machine it is built on)
#     macOS    ->  dist/PSP-Journal.app                an app bundle; zip it with
#                  ditto -c -k --keepParent PSP-Journal.app PSP-Journal-macos.zip
#
# PyInstaller packages for the system it runs on, so each of them has to be
# built on its own system.  CI does that (see ci.yml).  On macOS the
# environment variable PSP_JOURNAL_ARCH may ask for another architecture than
# the build machine's, such as universal2 (which needs a universal2 Python).
#
# Where the Pro version's files are in the tree (the folder pro/), the program
# is the Pro version: their package goes in, and the reader built from them,
# which has to be at pro/pspjournal_pro/reader/EBOOT.PBP.  RAVEN_BASE=1 in the
# environment builds this version there too.

import os
import platform
import re
import sys

from PyInstaller.utils.hooks import collect_data_files

with open(os.path.join(SPECPATH, "pspjournal", "__init__.py"), encoding="utf-8") as f:
    VERSION = re.search(r'^__version__ = "([^"]+)"', f.read(), re.M).group(1)

# CustomTkinter reads its theme files and fonts from disk when it is imported.
datas = collect_data_files("customtkinter")
# the window's icon, and the app's tile for the top of the window (tools/make_art.py)
datas += [("pspjournal/assets/app.ico", "pspjournal/assets"),
          ("pspjournal/assets/tile-*.png", "pspjournal/assets")]

PRO = os.path.join(SPECPATH, "pro")
pathex, hidden = [], []
if os.path.isfile(os.path.join(PRO, "pspjournal_pro", "__init__.py")) and os.environ.get("RAVEN_BASE") != "1":
    # (nothing in the program names these modules: pspjournal/edition.py looks for them)
    pathex = [PRO]
    hidden = ["pspjournal_pro"] + sorted(
        "pspjournal_pro." + name[:-3] for name in os.listdir(os.path.join(PRO, "pspjournal_pro"))
        if name.endswith(".py") and name != "__init__.py")
    reader = os.path.join(PRO, "pspjournal_pro", "reader", "EBOOT.PBP")
    if not os.path.isfile(reader):
        raise SystemExit("pro/pspjournal_pro/reader/EBOOT.PBP is not there: build the reader first "
                         "and copy it there (see pro/README.md).")
    datas += [(reader, "pspjournal_pro/reader")]

a = Analysis(
    ["psp_journal.py"],
    pathex=pathex,
    hiddenimports=hidden,
    datas=datas,
)
pyz = PYZ(a.pure)

if sys.platform == "darwin":
    # An app bundle is a folder: the program and its libraries side by side.
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name="PSP-Journal",
        console=False,
        upx=False,
        target_arch=os.environ.get("PSP_JOURNAL_ARCH") or None,
    )
    collected = COLLECT(exe, a.binaries, a.datas, name="PSP-Journal", upx=False)
    app = BUNDLE(
        collected,
        name="PSP-Journal.app",
        icon="pspjournal/assets/app.ico",          # (made into an .icns with Pillow)
        bundle_identifier="com.raven-suite.psp-journal",
        version=VERSION,
        info_plist={
            "CFBundleDisplayName": "PSP-Journal",
            "NSHighResolutionCapable": True,
            "LSApplicationCategoryType": "public.app-category.utilities",
        },
    )
elif sys.platform == "win32":
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        name="PSP-Journal",
        icon="pspjournal/assets/app.ico",
        console=False,          # a windowed program: no console behind the app
        upx=False,
    )
else:
    machine = {"amd64": "x86_64", "arm64": "aarch64"}.get(platform.machine().lower(),
                                                         platform.machine().lower())
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        name=f"PSP-Journal-{sys.platform.rstrip('0123456789')}-{machine}",
        upx=False,
    )
