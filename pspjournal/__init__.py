"""PSP-Journal: the downloader.

The package turns a book that is in a file, or an Archive of Our Own work,
into a small folder of text files that the PSP homebrew reader in
``psp_reader/`` can open:

    fetch.py     polite HTTP access to archiveofourown.org
    ao3.py       pulls title / author / chapters out of AO3's HTML
    css.py       a small CSS engine for AO3 "work skins"
    convert.py   HTML + CSS  ->  the reader's block markup
    textnorm.py  Unicode clean-up against the PSP font coverage table
    bundle.py    writes meta.txt, about.txt and chNN.txt
    ebook.py     a book in a file: what kind it is, and what all kinds share
    epub.py      EPUB 2 and 3
    kindle.py    Kindle books (MOBI, AZW3) without copy protection
    kindlefile.py  what is inside a Kindle file: records, text, index tables
    fb2.py       FictionBook
    word.py      Word documents (.docx)
    plaintext.py plain text and Markdown
    pipeline.py  from a pasted link or a file to a story folder
    edition.py   which version this is: this one, or the Pro version (comics, catalogs)
    library.py   the local library, copying to a memory stick, the PSP's requests
    gui.py       the desktop application
    display.py   the display the window opens on (Linux: X11, or XWayland)
    paths.py     where files are kept, from a checkout and as a packaged program
    console.py   terminal output for the packaged (windowed) program
"""

__version__ = "2.1.0"

# Version of the on-disk story format (docs/FORMAT.md).  The PSP reader
# refuses bundles with a newer major format than it understands.
FORMAT_VERSION = 1
