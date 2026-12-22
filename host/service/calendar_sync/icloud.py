"""iCloud Calendar over CalDAV. Uses an app-specific password, never the Apple ID password."""
from __future__ import annotations

import uuid
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, tzinfo
from typing import Any
from urllib.parse import urljoin

import httpx

from .google import OWN_NAMES
from .ics import expand, vevent

DAV = "DAV:"
CAL = "urn:ietf:params:xml:ns:caldav"
ROOT = "https://caldav.icloud.com/"


def _text(el: ET.Element, path: str) -> str:
    found = el.find(path, {"d": DAV, "c": CAL})
    return (found.text or "").strip() if found is not None and found.text else ""


class ICloudCalendar:
    def __init__(self, client: httpx.Client | None = None) -> None:
        self.client = client or httpx.Client(timeout=30, follow_redirects=True)

    def _propfind(self, url: str, auth: tuple[str, str], body: str, depth: str = "0") -> ET.Element:
        r = self.client.request("PROPFIND", url, auth=auth, content=body,
                                headers={"Depth": depth, "Content-Type": "application/xml"})
        r.raise_for_status()
        return ET.fromstring(r.text)

    def home(self, email: str, password: str) -> str:
        """The account's calendar home as a full URL. iCloud keeps each account on its own server
        (pNN-caldav.icloud.com): reads also work through caldav.icloud.com, but creating a calendar there is refused
        (HTTP 403), so new calendars must be made under this URL."""
        auth = (email, password)
        principal = self._propfind(ROOT, auth, """<?xml version="1.0"?>
<d:propfind xmlns:d="DAV:"><d:prop><d:current-user-principal/></d:prop></d:propfind>""")
        href = _text(principal, ".//d:current-user-principal/d:href")
        if not href:
            raise RuntimeError("iCloud did not return a principal. Check the app-specific password.")
        home_xml = self._propfind(_abs(href), auth, """<?xml version="1.0"?>
<d:propfind xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"><d:prop><c:calendar-home-set/></d:prop></d:propfind>""")
        home = _text(home_xml, ".//c:calendar-home-set/d:href")
        if not home:
            raise RuntimeError("iCloud did not return a calendar home.")
        return urljoin(_abs(href), home)

    def discover(self, email: str, password: str) -> list[dict[str, str]]:
        auth = (email, password)
        home = self.home(email, password)
        listing = self._propfind(home, auth, """<?xml version="1.0"?>
<d:propfind xmlns:d="DAV:"><d:prop><d:displayname/><d:resourcetype/></d:prop></d:propfind>""", depth="1")
        out = []
        for resp in listing.findall("d:response", {"d": DAV}):
            types = resp.find(".//d:resourcetype", {"d": DAV})
            if types is None or types.find("c:calendar", {"c": CAL}) is None:
                continue
            href_v = _text(resp, "d:href")
            name = _text(resp, ".//d:displayname") or href_v.rstrip("/").split("/")[-1]
            if href_v:
                out.append({"id": urljoin(home, href_v), "name": name, "primary": name.lower() in ("home", "calendar")})
        return out

    def events(self, email: str, password: str, calendar_url: str, start: datetime, end: datetime,
               local: tzinfo = UTC) -> list[dict[str, Any]]:
        """`local`: the user's zone, for times written without one."""
        body = f"""<?xml version="1.0"?>
<c:calendar-query xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"><d:prop><d:getetag/><c:calendar-data/></d:prop>
<c:filter><c:comp-filter name="VCALENDAR"><c:comp-filter name="VEVENT">
<c:time-range start="{start.astimezone(UTC).strftime('%Y%m%dT%H%M%SZ')}" end="{end.astimezone(UTC).strftime('%Y%m%dT%H%M%SZ')}"/>
</c:comp-filter></c:comp-filter></c:filter></c:calendar-query>"""
        r = self.client.request("REPORT", calendar_url, auth=(email, password), content=body,
                                headers={"Depth": "1", "Content-Type": "application/xml"})
        r.raise_for_status()
        root = ET.fromstring(r.text)
        out = []
        for resp in root.findall(".//d:response", {"d": DAV}):
            data = _text(resp, ".//c:calendar-data")
            href = _text(resp, "d:href")
            for ev in expand(data, start, end, local):
                ev["href"] = _abs(href) if href else ""
                out.append(ev)
        return out

    def ensure_pip(self, email: str, password: str, home_hint: str = "") -> str:
        """Pipsphere's own calendar: the one named so (or PIP, its name before 1.5), else a new one under the account's
        real calendar home (`home_hint` is only used when the server names no home)."""
        found = [c for c in self.discover(email, password) if c["name"] in OWN_NAMES]
        if found:
            return found[0]["id"]
        try:
            home = self.home(email, password)
        except RuntimeError:
            home = home_hint or ROOT
        # iCloud names its calendars by UUID and wants the component set spelled out
        url = f"{home.rstrip('/')}/{str(uuid.uuid4()).upper()}/"
        body = ('<?xml version="1.0" encoding="UTF-8"?><c:mkcalendar xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">'
                "<d:set><d:prop><d:displayname>Pipsphere</d:displayname><c:supported-calendar-component-set>"
                '<c:comp name="VEVENT"/></c:supported-calendar-component-set></d:prop></d:set></c:mkcalendar>')
        r = self.client.request("MKCALENDAR", url, auth=(email, password),
                                headers={"Content-Type": "application/xml"}, content=body)
        if r.status_code not in (201, 204, 405):
            # some servers want a PUT of a collection. A failed MKCALENDAR is still an error worth seeing.
            if r.status_code >= 400:
                r.raise_for_status()
        return url if r.status_code < 400 else url

    def put(self, email: str, password: str, url: str, uid: str, title: str, start: datetime, end: datetime) -> None:
        r = self.client.put(url, auth=(email, password), content=vevent(uid, title, start, end).encode(),
                            headers={"Content-Type": "text/calendar"})
        r.raise_for_status()


def _abs(href: str) -> str:
    if href.startswith("http"):
        return href
    return "https://caldav.icloud.com" + (href if href.startswith("/") else "/" + href)
