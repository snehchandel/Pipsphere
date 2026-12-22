from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))

TZ = ZoneInfo("America/Toronto")
os.environ["PIP_FEEDBACK_URL"] = ""  # no test ever writes to the real feedback sheet (ADR-078)


@pytest.fixture()
def now() -> datetime:
    return datetime(2026, 11, 23, 10, 0, tzinfo=TZ)  # Monday morning


@pytest.fixture()
def manager():  # type: ignore[no-untyped-def]
    from service.state.manager import DeviceStateManager
    from service.storage.db import Database

    clock = {"t": 1000.0}
    m = DeviceStateManager(Database(":memory:"), "America/Toronto", clock=lambda: clock["t"])
    m._clock = clock  # type: ignore[attr-defined]
    return m


@pytest.fixture(autouse=True)
def _no_real_local_ai(monkeypatch):  # type: ignore[no-untyped-def]
    """Tests never talk to an Ollama that may be running on the developer's PC (a closed port instead)."""
    monkeypatch.setenv("PIP_LOCAL_AI_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("PIP_SPEAKER_MODEL", "")  # MFCC voiceprints: no model download from a test
    monkeypatch.setenv("PIP_TUTORIAL", "0")  # no Tutorial folder: tests count notes and folders


@pytest.fixture(autouse=True)
def _one_time_zone(monkeypatch):  # type: ignore[no-untyped-def]
    """The app follows the computer's zone (ADR-077); tests are written for TZ, also on a CI runner set to UTC, where
    "today" is already tomorrow's date in the evening."""
    monkeypatch.setenv("PIP_TIMEZONE", TZ.key)


@pytest.fixture(autouse=True)
def _quiet_speakers(monkeypatch):  # type: ignore[no-untyped-def]
    """An alarm that rings in a test must not ring on the developer's speakers."""
    from service.daily import pc_audio

    monkeypatch.setattr(pc_audio, "play", lambda pcm, rate, keep_going: keep_going())


@pytest.fixture(autouse=True)
def _no_real_database(monkeypatch, tmp_path_factory):  # type: ignore[no-untyped-def]
    """A test that builds Settings without a database path (or with a misspelt one: unknown names are ignored) gets a
    throw-away database and prefs file, never the user's data/pip.db or data/settings.json."""
    d = tmp_path_factory.mktemp("pipdata")
    monkeypatch.setenv("PIP_DB_PATH", str(d / "pip.db"))
    monkeypatch.setenv("PIP_PREFS_PATH", str(d / "settings.json"))
