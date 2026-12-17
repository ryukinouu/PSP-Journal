"""Word documents (.docx) as a :class:`pspjournal.ao3.Work`.

The ``mammoth`` package turns a document into simple HTML by what its
paragraphs are (a heading, a list, a quote) and not by how they look, which is
what a small screen wants.  That page is then read as any web page is:
chapters begin at its headings.

Title and author are what the document's properties say, when they say
anything worth showing.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
import zipfile
from html import escape
from pathlib import Path

from .ao3 import Work
from .ebook import ZIP_ERRORS, BookError, html_book, one_line

__all__ = ["read_docx"]

# what Word writes as the author when nobody has told it a name
_NOBODY = frozenset(("", "user", "admin", "administrator", "owner", "author", "unknown",
                     "microsoft office user", "windows user", "office user", "home", "pc"))


def _properties(path: Path) -> tuple[str, str]:
    """(title, author) from the document's properties; "" for what is not there."""
    title = author = ""
    try:
        with zipfile.ZipFile(path) as archive:
            if "docProps/core.xml" not in archive.namelist():
                return "", ""
            info = archive.getinfo("docProps/core.xml")
            if info.file_size > 1024 * 1024:
                return "", ""
            root = ET.fromstring(archive.read(info))
    except (*ZIP_ERRORS, ET.ParseError, KeyError):
        return "", ""
    for element in root.iter():
        name = element.tag.rsplit("}", 1)[-1]
        if name == "title" and not title:
            title = one_line(element.text or "")
        elif name == "creator" and not author:
            author = one_line(element.text or "")
    if author.lower() in _NOBODY:
        author = ""
    return title, author


def read_docx(path: Path) -> Work:
    """Read a Word document.  Raises :class:`pspjournal.ebook.BookError` when
    it is damaged."""
    path = Path(path)
    try:
        import mammoth
    except ImportError as exc:
        raise BookError("Word documents are read with the mammoth package, which is not "
                        "installed (pip install -r requirements.txt).") from exc
    try:
        with open(path, "rb") as fh:
            # (a picture is left out; mammoth keeps its description, which is shown)
            page = mammoth.convert_to_html(
                fh, convert_image=mammoth.images.img_element(lambda image: {"src": ""})).value
    except Exception as exc:                                          # noqa: BLE001
        raise BookError(f"{path.name} is damaged, or not a Word document "
                        f"({str(exc) or type(exc).__name__}).") from exc
    title, author = _properties(path)
    head = f"<title>{escape(title)}</title>"
    if author:
        head += f'<meta name="author" content="{escape(author, quote=True)}">'
    return html_book(f"<html><head>{head}</head><body>{page}</body></html>", source="docx")
