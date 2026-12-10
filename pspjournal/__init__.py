"""PSP-Journal: the downloader.

The package turns an Archive of Our Own work into a small folder of text
files that the PSP homebrew reader in ``psp_reader/`` can open, and a page
that lists works into a catalog to browse there:

    fetch.py     polite HTTP access to archiveofourown.org
    ao3.py       pulls title / author / chapters out of AO3's HTML
    css.py       a small CSS engine for AO3 "work skins"
    convert.py   HTML + CSS  ->  the reader's block markup
    textnorm.py  Unicode clean-up against the PSP font coverage table
    bundle.py    writes meta.txt, about.txt and chNN.txt
    catalog.py   listing pages (a tag, a search, bookmarks) -> catalog files
    pipeline.py  from a pasted link or a saved file to a story folder or a catalog
    pro.py       Raven Suite Pro: is making catalogs switched on for this computer
    library.py   the local library, copying to a memory stick, the PSP's requests
    gui.py       the desktop application
    display.py   the display the window opens on (Linux: X11, or XWayland)
    paths.py     where files are kept, from a checkout and as a packaged program
    console.py   terminal output for the packaged (windowed) program
"""

__version__ = "1.4.1"

# Version of the on-disk story format (docs/FORMAT.md).  The PSP reader
# refuses bundles with a newer major format than it understands.
FORMAT_VERSION = 1
