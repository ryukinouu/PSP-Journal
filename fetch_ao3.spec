# -*- mode: python ; coding: utf-8 -*-
#
# PyInstaller recipe for the downloader as one executable that needs no Python:
#
#     pip install -r requirements-dev.txt
#     pyinstaller fetch_ao3.spec          ->  dist/AO3-PSP.exe  (dist/AO3-PSP on macOS and Linux)
#
# PyInstaller packages for the system it runs on, so the Windows executable
# has to be built on Windows.  CI does that on every push (see ci.yml).

from PyInstaller.utils.hooks import collect_data_files

# CustomTkinter reads its theme files and fonts from disk when it is imported.
datas = collect_data_files("customtkinter")
datas += [("ao3psp/assets/app.ico", "ao3psp/assets")]

a = Analysis(
    ["fetch_ao3.py"],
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
    name="AO3-PSP",
    icon="ao3psp/assets/app.ico",
    console=False,          # a windowed program: no console behind the app
    upx=False,
)
