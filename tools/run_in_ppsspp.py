#!/usr/bin/env python3
"""Developer helper: run the reader in PPSSPP under its autotest script.

Installs the freshly built EBOOT.PBP, a story and an autotest script into
PPSSPP's memory stick folder, starts the emulator, waits for the script to
finish, and collects the screenshots it took as PNG files.

With the default story and script this is the standard tour, the one CI plays
on the desktop build: the sample story and the sample catalogs, checked
against tests/autotest.expected and tests/requests.expected.  It runs in a
folder of its own on the memory stick (PSP/GAME/PSPJournalTest), which is
removed afterwards, so the stories, bookmarks and requests you have in PPSSPP
are neither in its way nor touched.

    python tools/run_in_ppsspp.py --ppsspp C:/path/to/ppsspp_win
    python tools/run_in_ppsspp.py --ppsspp ... --download      # the build CI released, no toolchain needed
    python tools/run_in_ppsspp.py --ppsspp ... --story output/Some_Story --script my_script.txt
    python tools/run_in_ppsspp.py --convert-only psp_reader/build/shots/shots   # just BMP -> PNG

With --story or --script the run uses the real folder (PSP/GAME/PSPJournal).
The autotest script is removed from it afterwards, so starting the reader by
hand in PPSSPP gives you the normal, interactive app.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pspjournal.catalog import CATALOG_FOLDER  # noqa: E402
from pspjournal.library import (APP_FOLDER, ReaderDownloadError, download_reader,  # noqa: E402
                                resolve_books_dir,
                            downloaded_reader, find_eboot)

EXECUTABLES = ("PPSSPPWindows64.exe", "PPSSPPWindows.exe", "PPSSPPSDL", "ppsspp")
TESTS = ROOT / "psp_reader" / "tests"
SAMPLE_STORY = TESTS / "sample_story"
SAMPLE_CATALOGS = TESTS / "sample_catalog"
TOUR = TESTS / "autotest.txt"
EXPECTED = TESTS / "autotest.expected"
EXPECTED_REQUESTS = TESTS / "requests.expected"
TEST_FOLDER = APP_FOLDER + "Test"       # the standard tour's own folder in PSP/GAME


def convert_shots(shots: Path, out: Path, scale: int = 1) -> list[Path]:
    """Convert every BMP in `shots` to a PNG in `out`."""
    from PIL import Image

    out.mkdir(parents=True, exist_ok=True)
    written = []
    for bmp in sorted(shots.glob("*.bmp")):
        image = Image.open(bmp).convert("RGB")
        if scale != 1:
            image = image.resize((image.width * scale, image.height * scale), Image.NEAREST)
        target = out / (bmp.stem + ".png")
        image.save(target, optimize=True)
        written.append(target)
    return written


def find_executable(ppsspp: Path) -> Path:
    for name in EXECUTABLES:
        if (ppsspp / name).is_file():
            return ppsspp / name
    raise SystemExit(f"No PPSSPP executable found in {ppsspp}")


def remove_test_folder(app_dir: Path) -> None:
    """Delete the standard tour's folder (and never any other)."""
    if app_dir.name == TEST_FOLDER and app_dir.parent.name == "GAME":
        for _ in range(10):                 # PPSSPP may hold a file for a moment after it is closed
            shutil.rmtree(app_dir, ignore_errors=True)
            if not app_dir.exists():
                break
            time.sleep(0.3)


def install(app_dir: Path, eboot: Path, story: Path, script: Path, fresh: bool) -> None:
    if fresh:
        remove_test_folder(app_dir)         # what an interrupted run left behind
    books = app_dir / "books"
    books.mkdir(parents=True, exist_ok=True)
    shutil.copy2(eboot, app_dir / "EBOOT.PBP")
    shutil.copy2(script, app_dir / "autotest.txt")

    target = books / story.name
    target.mkdir(exist_ok=True)
    for item in sorted(story.iterdir()):
        # like the downloader: never touch a bookmark that is already there
        if item.is_file() and item.name != "save.dat":
            shutil.copy2(item, target / item.name)
    if fresh:
        # the standard tour also browses the sample catalogs
        catalogs = app_dir / CATALOG_FOLDER
        catalogs.mkdir(exist_ok=True)
        for item in sorted(SAMPLE_CATALOGS.glob("*.txt")):
            shutil.copy2(item, catalogs / item.name)

    shots = app_dir / "shots"
    if shots.is_dir():
        for old in shots.iterdir():
            if old.suffix.lower() in (".bmp", ".txt"):
                old.unlink()


def compare(title: str, got: list[str], want: list[str]) -> bool:
    """Print how two lists of lines differ; True if they do not."""
    if got == want:
        return True
    print(f"--- {title}:")
    for number in range(max(len(got), len(want))):
        a = got[number] if number < len(got) else "(missing)"
        b = want[number] if number < len(want) else "(nothing)"
        if a != b:
            print(f"    got:      {a}")
            print(f"    expected: {b}")
    return False


def lines_of(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--ppsspp", type=Path, help="folder that contains the PPSSPP executable and memstick/")
    ap.add_argument("--story", type=Path, default=SAMPLE_STORY)
    ap.add_argument("--script", type=Path, default=TOUR)
    ap.add_argument("--out", type=Path, default=ROOT / "psp_reader" / "build" / "ppsspp_shots")
    ap.add_argument("--timeout", type=float, default=120.0, help="seconds to wait for the script to finish")
    ap.add_argument("--scale", type=int, default=1, help="enlarge the PNGs by this whole factor")
    ap.add_argument("--keep-open", action="store_true", help="leave PPSSPP running afterwards")
    ap.add_argument("--download", action="store_true",
                    help="test the latest released build (fetched from GitHub) instead of a local one")
    ap.add_argument("--convert-only", type=Path, metavar="DIR",
                    help="only convert the BMP files in DIR to PNG (into --out)")
    args = ap.parse_args()

    if args.convert_only:
        for path in convert_shots(args.convert_only, args.out, args.scale):
            print(path)
        return 0

    if not args.ppsspp:
        ap.error("--ppsspp is required (or use --convert-only)")
    if args.download:
        try:
            eboot = download_reader(ROOT)
        except ReaderDownloadError as exc:
            raise SystemExit(f"Could not download the reader: {exc}.")
    else:
        eboot = find_eboot(ROOT) or downloaded_reader(ROOT)
    if eboot is None:
        raise SystemExit("EBOOT.PBP not found: build the reader first (see README), or pass --download.")
    exe = find_executable(args.ppsspp)
    standard = args.story.resolve() == SAMPLE_STORY.resolve() and args.script.resolve() == TOUR.resolve()
    game = args.ppsspp / "memstick" / "PSP" / "GAME"
    # (a memory stick from the AO3-PSP days keeps its AO3Reader folder: see resolve_books_dir)
    app_dir = game / TEST_FOLDER if standard else resolve_books_dir(game).parent
    install(app_dir, eboot, args.story, args.script, fresh=standard)
    print(f"installed {eboot.relative_to(ROOT)} and {args.story.name} into {app_dir}")

    done = app_dir / "shots" / "done.txt"
    process = subprocess.Popen([str(exe), str(app_dir / "EBOOT.PBP")], cwd=str(args.ppsspp))
    deadline = time.monotonic() + args.timeout
    try:
        while not done.exists():
            if process.poll() is not None:
                print(f"PPSSPP exited early with code {process.returncode}")
                break
            if time.monotonic() > deadline:
                print(f"timed out after {args.timeout:.0f} s waiting for {done.name}")
                break
            time.sleep(0.5)
    finally:
        time.sleep(0.5)                     # let the last file be flushed
        if not args.keep_open and process.poll() is None:
            process.terminate()
        (app_dir / "autotest.txt").unlink(missing_ok=True)

    log = app_dir / "shots" / "log.txt"
    if log.exists():
        print("--- log.txt")
        print(log.read_text(encoding="utf-8", errors="replace").rstrip())
    written = convert_shots(app_dir / "shots", args.out, args.scale)
    print(f"--- {len(written)} screenshots in {args.out}")

    ok = done.exists() and bool(written)
    if standard:
        # the standard tour has a known outcome: the same checks `make -f desktop.mk shots` makes
        want = lines_of(EXPECTED)
        if compare("screens differ from tests/autotest.expected", lines_of(app_dir / "shots" / "states.txt"), want):
            print(f"--- all {len(want)} screens as expected")
        else:
            ok = False
        # a scripted run keeps the stories it asked for apart from the real requests.txt
        if compare("requests differ from tests/requests.expected",
                   lines_of(app_dir / "shots" / "requests.txt"), lines_of(EXPECTED_REQUESTS)):
            print("--- the requests file as expected")
        else:
            ok = False
        # the tour ends by removing a catalog and the story: they must be gone
        # from the memory stick, and nothing else
        left = sorted(p.name for p in (app_dir / "books").iterdir()) + \
            sorted(p.name for p in (app_dir / CATALOG_FOLDER).iterdir())
        if left == ["Bookmarks_by_harrow_reader.txt"]:
            print("--- the removed story and catalog are gone from the memory stick")
        else:
            print(f"--- after removing the story and a catalog, the memory stick holds: {left}")
            ok = False
        if not args.keep_open:
            remove_test_folder(app_dir)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
