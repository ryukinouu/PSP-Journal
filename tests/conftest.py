import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture
def fixture_html():
    def load(name: str) -> str:
        return (FIXTURES / name).read_text(encoding="utf-8")
    return load


# -- a fake network ----------------------------------------------------------

class FakeResponse:
    def __init__(self, status=200, text="", headers=None, url=""):
        self.status_code = status
        self.text = text
        self.headers = headers or {}
        self.url = url
        self.encoding = "utf-8"


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.headers = {}
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append(url)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        if not item.url:
            item.url = url
        return item


class FakeClock:
    """Time that only moves when the fetcher waits."""
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def make_fetcher(responses, **kw):
    from pspjournal.fetch import Fetcher

    clock = FakeClock()
    cancel = threading.Event()
    # waiting advances the fake clock instead of sleeping
    cancel.wait = lambda timeout=None: setattr(clock, "now", clock.now + (timeout or 0)) or False
    messages = []
    fetcher = Fetcher(session=FakeSession(responses), cancel=cancel, clock=clock,
                      on_status=messages.append, **kw)
    return fetcher, clock, messages
