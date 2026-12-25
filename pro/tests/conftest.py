# Part of PSP-Journal Pro. Copyright (C) 2026 Mahir Hassan. Licensed under GPL-3.0-or-later (see LICENSE).
"""The Pro version's tests use what the others use (tests/conftest.py, here
under the name ``journal_tests``), and run as a supporter's computer would."""

import importlib.util
import sys
from pathlib import Path

import pytest

PRO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PRO.parent))
sys.path.insert(0, str(PRO / "tools"))

_spec = importlib.util.spec_from_file_location("journal_tests", PRO.parent / "tests" / "conftest.py")
journal_tests = importlib.util.module_from_spec(_spec)
sys.modules["journal_tests"] = journal_tests
_spec.loader.exec_module(journal_tests)

# its fixtures are for the tests here too; and its other names are here because the
# tests beside it ask "conftest" for them, which is this file when both folders are run
from journal_tests import *  # noqa: E402,F401,F403


@pytest.fixture(autouse=True)
def pro_is_switched_on(monkeypatch):
    """Tests convert comics as a supporter would: whether
    this computer has Raven Suite Pro does not matter (test_entitlement.py
    and test_comic.py try both ways)."""
    from pspjournal_pro import jobs

    monkeypatch.setattr(jobs, "comics_allowed", lambda: True)
