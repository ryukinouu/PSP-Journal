"""Polite HTTP access to archiveofourown.org.

AO3 is a volunteer-run, donation-funded archive, so this client is written to
be a good citizen rather than a fast one:

* it says what it is - the User-Agent identifies an automated tool (AO3 routes
  self-declared bots to their own server pool instead of blocking them),
* one request per work (``view_full_work``), and one per page of a listing the
  user asked for a catalog of - it reads the pages it was pointed at and never
  wanders off along the links in them,
* a minimum gap between requests,
* on ``429 Too Many Requests`` / ``503`` it waits (honouring ``Retry-After``)
  and retries a few times with exponential back-off, then gives up cleanly,
* it never tries to get around bot protection or logins: when AO3 says no, the
  user is pointed at AO3's own **Download -> HTML** button, whose file can be
  imported instead.
"""

from __future__ import annotations

import random
import threading
import time
from typing import Callable, Optional

import requests

from . import __version__
from .ao3 import (AO3Error, AdultContentError, RestrictedWorkError, WorkNotFoundError,
                  work_url)

__all__ = ["Fetcher", "BusyError", "BlockedError", "CancelledError", "DEFAULT_USER_AGENT"]

DEFAULT_USER_AGENT = (
    f"offline-reader-bot/{__version__} "
    "(personal e-reader download tool; one request per work or listing page; python-requests)"
)

_RETRY_STATUSES = {429, 500, 502, 503, 504, 520, 521, 522, 523, 524, 525}
StatusCallback = Callable[[str], None]


class BusyError(AO3Error):
    """AO3 kept answering "too busy" until we ran out of retries."""


class BlockedError(AO3Error):
    """AO3 (or its CDN) refused an automated request outright."""


class CancelledError(AO3Error):
    """The user cancelled while we were waiting."""


class Fetcher:
    """Downloads work pages, one at a time, with rate limiting and back-off."""

    def __init__(
        self,
        user_agent: str = DEFAULT_USER_AGENT,
        min_interval: float = 5.0,
        max_attempts: int = 6,
        base_backoff: float = 20.0,
        max_backoff: float = 300.0,
        on_status: Optional[StatusCallback] = None,
        session: Optional[requests.Session] = None,
        cancel: Optional[threading.Event] = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.min_interval = min_interval
        self.max_attempts = max_attempts
        self.base_backoff = base_backoff
        self.max_backoff = max_backoff
        self.on_status = on_status or (lambda msg: None)
        self.cancel = cancel or threading.Event()
        self._clock = clock
        self._last_request = float("-inf")
        self.session = session or requests.Session()
        self.session.headers.update({
            "User-Agent": user_agent,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "en",
        })

    # -- waiting -----------------------------------------------------------

    def _wait(self, seconds: float, why: str = "") -> None:
        """Sleep in small slices so a cancel request is noticed quickly."""
        deadline = self._clock() + seconds
        last_shown = None
        while True:
            if self.cancel.is_set():
                raise CancelledError("Cancelled.")
            remaining = deadline - self._clock()
            if remaining <= 0:
                return
            if why:
                shown = int(remaining) + 1
                if shown != last_shown:
                    self.on_status(why.format(seconds=shown))
                    last_shown = shown
            self.cancel.wait(min(0.25, remaining))

    def _backoff(self, attempt: int, response: Optional[requests.Response]) -> float:
        if response is not None:
            header = response.headers.get("Retry-After", "")
            if header.isdigit():
                return min(float(header) + 1.0, self.max_backoff)
        delay = self.base_backoff * (2 ** (attempt - 1))
        return min(delay, self.max_backoff) * random.uniform(0.85, 1.15)

    # -- requests ----------------------------------------------------------

    def get(self, url: str) -> requests.Response:
        """GET with rate limiting and retries.  Returns a 2xx/3xx/4xx response."""
        response: Optional[requests.Response] = None
        for attempt in range(1, self.max_attempts + 1):
            gap = self._last_request + self.min_interval - self._clock()
            if gap > 0:
                self._wait(gap)
            if self.cancel.is_set():
                raise CancelledError("Cancelled.")
            self._last_request = self._clock()
            try:
                response = self.session.get(url, timeout=(15, 90), allow_redirects=True)
            except requests.RequestException as exc:
                response = None
                problem = f"Network problem ({type(exc).__name__})"
            else:
                if response.status_code not in _RETRY_STATUSES:
                    return response
                problem = ("AO3's servers for automated tools are busy"
                           if response.status_code == 429
                           else f"AO3 answered with error {response.status_code}")
            if attempt == self.max_attempts:
                break
            delay = self._backoff(attempt, response)
            self._wait(delay, f"{problem}. Retrying in {{seconds}} s "
                              f"(attempt {attempt + 1} of {self.max_attempts})...")
        if response is None:
            raise AO3Error("Could not reach archiveofourown.org. Check your internet connection.")
        raise BusyError(
            "AO3 is too busy to serve automated downloads right now. Try again later, or use "
            "AO3's own Download > HTML button in your browser and import that file here.")

    def get_work_html(self, work_id: str, allow_adult: bool = False) -> tuple[str, str]:
        """Fetch the full text of a work.  Returns ``(html, url)``."""
        url = work_url(work_id, full=True, adult=allow_adult)
        self.on_status(f"Requesting work {work_id} from AO3...")
        response = self.get(url)
        final_url = response.url or url

        if response.status_code == 404:
            raise WorkNotFoundError("AO3 has no work at this address (it may have been deleted).")
        if "/users/login" in final_url or "restricted=true" in final_url:
            raise RestrictedWorkError(
                "This work is only visible to logged-in AO3 users. Open it in your browser, use "
                "Download > HTML, and import that file here.")
        if response.status_code in (401, 403) or response.headers.get("cf-mitigated"):
            raise BlockedError(
                "AO3 refused this automated request. Open the work in your browser, use "
                "Download > HTML, and import that file here.")
        if response.status_code >= 400:
            raise AO3Error(f"AO3 answered with error {response.status_code}.")

        html = _decoded(response)
        if not allow_adult and "This work could have adult content" in html and 'id="workskin"' not in html:
            raise AdultContentError(
                "AO3 marks this work as adult content and asks readers to confirm before viewing "
                "it. Tick the adult-content option to confirm and try again.")
        return html, work_url(work_id)

    def get_listing_html(self, url: str) -> tuple[str, str]:
        """Fetch one page of a listing (a tag's works, a search, bookmarks...).

        Returns ``(html, final_url)``; the final address is what the page's
        own "next" link is relative to.
        """
        try:
            response = self.get(url)
        except BusyError:
            # the advice for a work (its Download button) does not fit a listing
            raise BusyError(
                "AO3 is too busy to serve automated tools right now. Try again later, or open "
                "the page in your browser, save it (Ctrl+S) and import that file here.") from None
        final_url = response.url or url

        if response.status_code == 404:
            raise AO3Error("AO3 has no page at this address.")
        if "/users/login" in final_url:
            raise RestrictedWorkError(
                "AO3 only shows this page to logged-in users. Open it in your browser, save the "
                "page (Ctrl+S) and import that file here.")
        if response.status_code in (401, 403) or response.headers.get("cf-mitigated"):
            raise BlockedError(
                "AO3 refused this automated request. Open the page in your browser, save it "
                "(Ctrl+S) and import that file here.")
        if response.status_code >= 400:
            raise AO3Error(f"AO3 answered with error {response.status_code}.")
        return _decoded(response), final_url


def _decoded(response: requests.Response) -> str:
    response.encoding = response.encoding or "utf-8"
    if response.encoding.lower() in ("iso-8859-1", "latin-1"):
        response.encoding = "utf-8"              # AO3 is always UTF-8
    return response.text
