"""The time zone is the computer's own unless PIP_TIMEZONE names another (ADR-077)."""
from __future__ import annotations

from service import config


def test_empty_is_the_computers_zone_and_a_name_wins(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("PIP_TIMEZONE", raising=False)
    monkeypatch.setattr("tzlocal.get_localzone_name", lambda: "Asia/Tokyo")
    assert config.Settings(_env_file=None).pip_timezone == "Asia/Tokyo"
    assert config.Settings(_env_file=None, pip_timezone="Europe/Paris").pip_timezone == "Europe/Paris"
    assert config.Settings(_env_file=None, pip_timezone="Not/AZone").pip_timezone == "Asia/Tokyo"


def test_a_zone_that_cannot_be_read_is_utc(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    def broken() -> str:
        raise RuntimeError("no zone")

    monkeypatch.setattr("tzlocal.get_localzone_name", broken)
    assert config.system_timezone() == "UTC"
