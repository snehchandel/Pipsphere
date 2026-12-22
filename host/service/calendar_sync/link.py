"""A calendar read from its private web address (iCalendar feed) - no sign-in, no developer account (ADR-077).

Google Calendar ("Secret address in iCal format"), Outlook ("Publish a calendar", ICS) and most other calendars hand
out such a link. Whoever has it can read the calendar, so it is kept in the system's key store like a password and
never logged or shown again. Reading only: Pipsphere can't write to a calendar through a link."""
from __future__ import annotations

import logging
import re
from datetime import datetime, tzinfo
from typing import Any
from urllib.parse import urlparse

import httpx

from ..webclient import ssl_context
from .ics import calendar_name, expand

MAX_BYTES = 25_000_000  # a calendar with many years in it is a few MB
logging.getLogger("httpx").setLevel(logging.WARNING)  # its INFO lines carry the whole address


class LinkError(ValueError):
    """The address can't be used; the text says what to do (never the address itself)."""


def clean_url(url: str) -> str:
    url = url.strip().strip("<>\"'")
    url = re.sub(r"^webcals?://", "https://", url, flags=re.I)
    p = urlparse(url)
    host = (p.hostname or "").lower()
    if p.scheme != "https" or "." not in host:
        raise LinkError("Paste the whole address. It starts with https:// (or webcal://).")
    if host.endswith("google.com") and not p.path.lower().endswith(".ics"):
        raise LinkError("That is the calendar's page, not its secret address. In Google Calendar's settings, copy "
                        "\"Secret address in iCal format\" - it ends in .ics.")
    return url


class CalendarLink:
    def __init__(self, client: httpx.Client | None = None) -> None:
        self._client = client

    @property
    def client(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(timeout=30, follow_redirects=True, verify=ssl_context())
        return self._client

    def fetch(self, url: str) -> str:
        with self.client.stream("GET", url) as r:
            r.raise_for_status()
            data = bytearray()
            for chunk in r.iter_bytes():
                data += chunk
                if len(data) > MAX_BYTES:
                    raise LinkError("That calendar is too large to read.")
        text = data.decode("utf-8", errors="replace").lstrip("\ufeff \r\n")
        if not text.upper().startswith("BEGIN:VCALENDAR"):
            raise LinkError("That address opens a web page, not a calendar. Copy the one that ends in .ics.")
        return text

    def name(self, url: str) -> str:
        """Checks the address by reading it once; the calendar's own name, or "Calendar"."""
        return calendar_name(self.fetch(url)) or "Calendar"

    def events(self, url: str, start: datetime, end: datetime, local: tzinfo) -> list[dict[str, Any]]:
        return expand(self.fetch(url), start, end, local)
