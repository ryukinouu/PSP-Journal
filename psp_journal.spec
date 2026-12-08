# -*- mode: python ; coding: utf-8 -*-
#
# PyInstaller recipe for the downloader as one executable that needs no Python:
#
#     pip install -r requirements-dev.txt
#     pyinstaller psp_journal.spec          ->  dist/PSP-Journal.exe  (dist/PSP-Journal on macOS and Linux)
#
# PyInstaller packages for the system it runs on, so the Windows executable
# has to be built on Windows.  CI does that on every push (see ci.yml).

from PyInstaller.utils.hooks import collect_data_files

# CustomTkinter reads its theme files and fonts from disk when it is imported.
datas = collect_data_files("customtkinter")
# the window's icon, and the app's tile for the top of the window (tools/make_art.py)
datas += [("pspjournal/assets/app.ico", "pspjournal/assets"),
          ("pspjournal/assets/tile-*.png", "pspjournal/assets")]

a = Analysis(
    ["psp_journal.py"],
    datas=datas,
    # CustomTkinter can show images through Pillow; this app has none, and
    # leaving Pillow out keeps the result the same whether or not the build
    # machine happens to have it installed.
    excludes=["PIL"],
)
pyz = PYZ(a.pure)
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
