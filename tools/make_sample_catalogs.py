#!/usr/bin/env python3
"""Developer helper: rebuild the catalogs that the reader's tests browse.

The files in psp_reader/tests/sample_catalog/ are what the downloader makes
of the listing pages in tests/fixtures/, so the reader is tested against the
downloader's real output rather than a hand-written imitation of it.  Run
this after changing the catalog writer or those pages:

    python tools/make_sample_catalogs.py

tests/test_catalog.py fails for as long as the two disagree.
"""

from __future__ import annotations

import datetime
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pspjournal.catalog import Catalog, parse_listing, render_catalog  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
SAMPLES = ROOT / "psp_reader" / "tests" / "sample_catalog"
DATE = datetime.date(2026, 12, 3)

# file name -> (listing page, the address it stands for)
SOURCES = {
    "Bookmarks_by_harrow_reader.txt": ("listing_bookmarks.html",
                                       "https://archiveofourown.org/users/harrow_reader/bookmarks"),
    "Works_in_Lighthouses.txt": ("listing_tag.html",
                                 "https://archiveofourown.org/tags/Lighthouses/works"),
}


def sample_catalogs() -> dict[str, str]:
    """The text each sample catalog should have, by file name."""
    out = {}
    for name, (fixture, url) in SOURCES.items():
        page = parse_listing((FIXTURES / fixture).read_text(encoding="utf-8"), url)
        catalog = Catalog(page.title, url, page.blurbs, total=page.total, pages=1,
                          skipped=page.skipped, complete=not page.next_url)
        out[name] = render_catalog(catalog, today=DATE)
    return out


def main() -> int:
    SAMPLES.mkdir(parents=True, exist_ok=True)
    for name, text in sample_catalogs().items():
        with open(SAMPLES / name, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        print(f"wrote {SAMPLES / name} ({len(text.encode('utf-8'))} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
