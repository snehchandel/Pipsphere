"""Remove personal data from text before an error report leaves the PC (ADR-056).

What goes: keys and tokens (the Kimi key, the link token, connected-app keys, anything key-shaped, "password=..."),
e-mail addresses, IP and MAC addresses, Wi-Fi network names, the away-link host, the weather town, folders under the
user's home (Windows C:\\Users\\<name>, macOS /Users/<name>, Linux /home/<name>), the PC and account name, people's
names (meeting speakers, remembered voices, the user's own name), and the user's own words: titles of tasks, steps,
reminders, alarms, notes and meetings, and any 6 words in a row from a transcript, summary, note, voice command or
parked thought. Quoted text that is not a code identifier is dropped too ('<text>'), because log messages quote
what they were working on.

The lists are built from this PC's own database and settings each time a report is made and are never stored.
"""
from __future__ import annotations

import getpass
import json
import os
import re
import socket
import sqlite3
from collections.abc import Iterable
from pathlib import Path
from typing import Any

N = 6  # words in a row that count as the user's own text
_STOP = frozenset(("a an and are as at be but by do for from have he i if in is it its me my no not of on or our so "
                   "that the then there they this to us was we what with you your yeah okay ok um uh like just know "
                   "think").split())
_DEFAULT_SPEAKER = re.compile(r"^Speaker \d+$")

PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # secrets first, so nothing below half-replaces them
    (re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 <secret>"),
    (re.compile(r"(?i)\b(password|passwd|pwd|pass|token|secret|api[_-]?key|apikey|key|psk|authorization)"
                r"(\s*[=:]\s*|\"\s*:\s*\"|'\s*:\s*')([^\s\"',;&}]+)"), r"\1\2<secret>"),
    (re.compile(r"\b(sk|pk|rk)-[A-Za-z0-9_-]{16,}\b"), "<secret>"),
    (re.compile(r"\b(ghp|gho|ghu|ghs|github_pat|xox[abpr]|AKIA)[A-Za-z0-9_-]{12,}\b"), "<secret>"),
    (re.compile(r"\bpip_[A-Za-z0-9_-]{12,}\b"), "<secret>"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"), "<secret>"),  # JWT
    (re.compile(r"\b[0-9a-fA-F]{32,}\b"), "<hex>"),
    (re.compile(r"\b[A-Za-z0-9+/]{40,}={0,2}"), "<secret>"),  # long base64
    # where and who
    (re.compile(r"(?<![\w.@-])[\w.+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+"), "<email>"),
    (re.compile(r"(?<![0-9A-Fa-f:])([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f:])"), "<mac>"),
    (re.compile(r"(?<![\d.])(?!127\.0\.0\.1(?![\d.]))(?!0\.0\.0\.0(?![\d.]))"
                r"((25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(25[0-5]|2[0-4]\d|1?\d?\d)(?![\d.])"), "<ip>"),
    # IPv6: eight groups, or a "::" shortening - never "10:00:00" (a time)
    (re.compile(r"(?i)(?<![\w:])(?:(?:[0-9a-f]{1,4}:){7}[0-9a-f]{1,4}|(?:[0-9a-f]{1,4}:){1,6}:(?:[0-9a-f]{1,4}"
                r"(?::[0-9a-f]{1,4}){0,5})?|::[0-9a-f]{1,4}(?::[0-9a-f]{1,4}){0,6})(?![\w:])"), "<ip>"),
    (re.compile(r"(?i)\b([A-Z]:[\\/]+(?:Users|Documents and Settings)[\\/]+)[^\\/\s\"'<>|]+"), r"\1<user>"),
    (re.compile(r"(?<![\w.])(/Users/|/home/)[^/\s\"'<>]+"), r"\1<user>"),
    (re.compile(r"(?i)\b(ssid|wifi_ssid|network_name)(\s*[=:]\s*|\"\s*:\s*\")([^\s\"',;}]+)"), r"\1\2<private>"),
    (re.compile(r"\b[a-z0-9][a-z0-9-]*\.(local|lan|ts\.net)\b"), "<host>"),  # mDNS and tailnet names
]
# quoted text: code identifiers stay ('busy_kind', "TRANSCRIBING", 'service.meetings'), anything else is the user's
_QUOTED = re.compile(r"(?P<q>['\"])(?P<t>[^'\"\n]{1,400})(?P=q)")
_IDENT = re.compile(r"^(?:[a-z_][a-z0-9_.:/-]*|[A-Z][A-Z0-9_]*|<[a-z]+>|[\d.:, -]+"
                    r"|(?:[A-Za-z]:)?[\\/][^'\"\n]*\.(?:py|pyc|pyd|dll|so|dylib|exe))$")  # code files in tracebacks


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+(?:'[a-z0-9]+)*", text.lower())


def _shingles(ws: list[str]) -> set[tuple[str, ...]]:
    return {g for g in (tuple(ws[i:i + N]) for i in range(len(ws) - N + 1)) if sum(w not in _STOP for w in g) >= 2}


class Scrubber:
    def __init__(self, names: Iterable[str] = (), literals: Iterable[str] = (), titles: Iterable[str] = (),
                 texts: Iterable[str] = (), secrets: Iterable[str] = ()) -> None:
        self.secrets = sorted({s for s in secrets if s and len(s) >= 6}, key=len, reverse=True)
        self.literals = sorted({s.strip() for s in literals if s and len(s.strip()) >= 3}, key=len, reverse=True)
        self.names = sorted({n for n in names if n and len(n) >= 3}, key=len, reverse=True)
        self.titles: list[re.Pattern[str]] = []
        self.grams: set[tuple[str, ...]] = set()
        for t in titles:
            ws = _words(t)
            if len(ws) >= 2 or (len(ws) == 1 and len(ws[0]) >= 5 and ws[0] not in _STOP):
                self.titles.append(re.compile(r"(?i)(?<![a-z0-9])" + r"[^a-z0-9]+".join(map(re.escape, ws)) + r"(?![a-z0-9])"))
            self.grams |= _shingles(ws)
        for t in texts:
            self.grams |= _shingles(_words(t))
        self.titles.sort(key=lambda p: len(p.pattern), reverse=True)
        self._name_re = (re.compile(r"(?<![A-Za-z])(" + "|".join(map(re.escape, self.names)) + r")(?![A-Za-z])")
                         if self.names else None)

    # ---- from this PC ----------------------------------------------------------------------------------------
    @classmethod
    def for_pc(cls, db_path: str | Path | None, prefs: dict[str, Any], secrets: Iterable[str] = (),
               extra_literals: Iterable[str] = ()) -> Scrubber:
        names: set[str] = set()
        literals: set[str] = set(extra_literals)
        titles: list[str] = []
        texts: list[str] = []
        if db_path and str(db_path) != ":memory:" and Path(db_path).is_file():
            titles, texts, people = _from_db(Path(db_path))
            names |= people
        me = str(prefs.get("my_name") or "").strip()
        names |= {w for w in re.findall(r"[A-Za-z][A-Za-z'-]+", me) if len(w) >= 3}
        if me:
            literals.add(me)
        net = prefs.get("device_net") or {}
        if isinstance(net, dict):
            literals |= {str(net.get(k) or "") for k in ("ssid", "ip", "host")}
        literals.add(str(prefs.get("away_host") or ""))
        relays = prefs.get("away_relay_hosts") or []
        if isinstance(relays, list):
            literals |= {str(h) for h in relays}
        loc = prefs.get("weather_location") or {}
        if isinstance(loc, dict):
            names.add(str(loc.get("name") or ""))
            for k in ("latitude", "longitude"):
                if isinstance(loc.get(k), (int, float)):
                    literals.add(f"{float(loc[k]):.2f}")
        for k in ("obsidian_vault", "recordings_dir"):
            literals.add(str(prefs.get(k) or ""))
        vocab = prefs.get("vocabulary") or []
        if isinstance(vocab, list):  # the user's own words: names, products, places
            names |= {str(v) for v in vocab if len(str(v)) >= 3}
        literals |= _pc_identity()
        return cls(names=names, literals=literals, titles=titles, texts=texts, secrets=secrets)

    # ---- scrubbing ----------------------------------------------------------------------------------------------
    def text(self, s: str) -> str:
        if not s:
            return s
        for sec in self.secrets:
            s = s.replace(sec, "<secret>")
        for lit in self.literals:
            s = re.sub(re.escape(lit), "<private>", s, flags=re.IGNORECASE)
        for t in self.titles:  # the user's own words first: a title may contain a name
            s = t.sub("<text>", s)
        s = self._drop_own_text(s)
        for pat, rep in PATTERNS:
            s = pat.sub(rep, s)
        if self._name_re:
            s = self._name_re.sub("<name>", s)
        return _QUOTED.sub(lambda m: m.group(0) if _IDENT.match(m.group("t")) else f"{m.group('q')}<text>{m.group('q')}", s)

    def _drop_own_text(self, s: str) -> str:
        if not self.grams:
            return s
        toks = list(re.finditer(r"[A-Za-z0-9]+(?:'[A-Za-z0-9]+)*", s))
        ws = [t.group(0).lower() for t in toks]
        hit = [False] * len(ws)
        for i in range(len(ws) - N + 1):
            if tuple(ws[i:i + N]) in self.grams:
                for j in range(i, i + N):
                    hit[j] = True
        if not any(hit):
            return s
        out, pos, i = [], 0, 0
        while i < len(toks):
            if not hit[i]:
                i += 1
                continue
            j = i
            while j + 1 < len(toks) and hit[j + 1]:
                j += 1
            out += [s[pos:toks[i].start()], "<text>"]
            pos = toks[j].end()
            i = j + 1
        out.append(s[pos:])
        return "".join(out)

    def value(self, v: Any, key: str = "") -> Any:
        """Scrub a JSON-like value; keys that are personal by nature lose their value entirely."""
        if key and DROP_KEYS.search(key):
            return "<removed>"
        if isinstance(v, dict):
            return {k: self.value(x, str(k)) for k, x in v.items()}
        if isinstance(v, list):
            return [self.value(x) for x in v]
        if isinstance(v, str):
            return self.text(v)
        return v

    def lines(self, text: str, max_line: int = 2000) -> str:
        return "\n".join(self.text(line[:max_line]) for line in text.splitlines())

    def json(self, v: Any) -> str:
        return json.dumps(self.value(v), indent=2, ensure_ascii=False, default=str)


DROP_KEYS = re.compile(r"(?i)^(ssid|bssid|ip|ip_addr|ipv4|ipv6|gateway|gw|netmask|dns|mac|mac_addr|host|hostname|"
                       r"password|psk|token|key|api_key|secret|name|title|text|transcript|label|my_name|email|"
                       r"location|lat|latitude|lon|longitude|address|remote|away_host|vault|path)$")


def _from_db(db: Path) -> tuple[list[str], list[str], set[str]]:
    try:
        c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    except sqlite3.Error:
        return [], [], set()

    def rows(sql: str) -> list[str]:
        try:
            return [str(r[0]) for r in c.execute(sql) if r[0]]
        except sqlite3.Error:
            return []  # an older database without that table or column

    people: set[str] = set()
    for n in rows("select name from meeting_speakers") + rows("select name from speaker_profiles"):
        if not _DEFAULT_SPEAKER.match(n):
            people.add(n)
            people |= {w for w in re.findall(r"[A-Za-z][A-Za-z'-]+", n) if len(w) >= 3 and w[0].isupper()}
    titles = (rows("select title from meetings") + rows("select title from tasks") + rows("select title from steps")
              + rows("select title from parked_tasks") + rows("select title from reminders") + rows("select title from alarms")
              + rows("select title from notes") + rows("select name from folders") + rows("select name from tags")
              + rows("select title from chats") + rows("select title from calendar_events"))
    texts = (rows("select text from meeting_segments") + rows("select raw_text from meeting_segments")
             + rows("select transcript from voice_sessions") + rows("select summary_json from meetings")
             + rows("select notes from meetings") + rows("select source_text from parked_tasks")
             + rows("select tts_script from alarms") + rows("select body from notes") + rows("select note from tasks")
             + rows("select note from reminders"))
    c.close()
    return titles, texts, people


def _pc_identity() -> set[str]:
    out: set[str] = set()
    home = Path.home()
    out |= {str(home), home.as_posix(), home.name}
    for get in (getpass.getuser, socket.gethostname, lambda: os.environ.get("COMPUTERNAME", ""),
                lambda: os.environ.get("USERDOMAIN", "")):
        try:
            out.add(str(get() or ""))
        except Exception:
            pass
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            if not ip.startswith("127."):
                out.add(ip)
    except OSError:
        pass
    return {x for x in out if len(x) >= 3}
