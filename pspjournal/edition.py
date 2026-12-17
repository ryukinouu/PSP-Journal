"""Which PSP-Journal this is: the one in this repository, or the Pro version.

The Pro version is this program with one more package beside it,
``pspjournal_pro`` (``pro/`` in its own tree; it is not part of this
repository).  It makes catalogs to browse on the PSP and converts comics:
manga, manhwa, manhua and webtoons.  Where that package is, the pipeline, the
window and the command line hand such work to it.  Where it is not, they say
in a line what it comes with.

``RAVEN_BASE=1`` in the environment runs this version from a tree that has
the Pro version's package as well.
"""

from __future__ import annotations

import importlib
import importlib.util
import os
import sys
from pathlib import Path

from . import __version__

__all__ = ["PRO", "VERSION", "HOW", "PRO_LINE", "comes_with_pro", "pro"]

_PACKAGE = "pspjournal_pro"

HOW = "Raven Suite installs the Pro version of PSP-Journal once Pro is on."
PRO_LINE = "Catalogs, manga and webtoons come with Raven Suite Pro."


def _is_there() -> bool:
    if not getattr(sys, "frozen", False):
        if os.environ.get("RAVEN_BASE") == "1":
            return False
        folder = Path(__file__).resolve().parent.parent / "pro"
        if (folder / _PACKAGE / "__init__.py").is_file() and str(folder) not in sys.path:
            sys.path.insert(0, str(folder))
    try:
        return importlib.util.find_spec(_PACKAGE) is not None
    except (ImportError, ValueError):
        return False


PRO = _is_there()
VERSION = __version__ + (" Pro" if PRO else "")


def pro(part: str = ""):
    """The Pro version's package, or the module ``part`` of it.  Only asked
    for where :data:`PRO` is true."""
    return importlib.import_module(_PACKAGE + ("." + part if part else ""))


def comes_with_pro(what: str) -> str:
    """The line for something this version does not do: ``what`` in the plural."""
    return f"{what} come with Raven Suite Pro. {HOW}"
