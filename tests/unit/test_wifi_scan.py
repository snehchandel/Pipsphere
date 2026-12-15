"""Nearby Wi-Fi networks from this PC's adapter: one row per name, 2.4 GHz networks first, names kept exact."""
from __future__ import annotations

import sys

from service.device.wifi_scan import band_of, decode_ssid, merge, scan


def test_bands_from_centre_frequency() -> None:
    assert band_of(2_437_000) == "2.4" and band_of(5_180_000) == "5" and band_of(5_955_000) == "6"
    assert band_of(0) == ""


def test_names_keep_their_exact_characters() -> None:
    assert decode_ssid("Alex’s iPhone".encode()) == "Alex’s iPhone"  # the curly apostrophe survives
    assert decode_ssid(b"caf\xe9") == "caf\xe9"  # not UTF-8: read as Latin-1, never dropped


def test_merge_groups_access_points_and_puts_pip_networks_first() -> None:
    rows = merge([
        {"ssid": "Home", "signal": 60, "band": "5", "secured": True},
        {"ssid": "Home", "signal": 80, "band": "2.4", "secured": True},
        {"ssid": "Fast5", "signal": 99, "band": "5", "secured": True},
        {"ssid": "Cafe", "signal": 40, "band": "2.4", "secured": False},
        {"ssid": "", "signal": 90, "band": "2.4", "secured": True},  # hidden: left out
    ])
    assert [r["ssid"] for r in rows] == ["Home", "Cafe", "Fast5"]
    home = rows[0]
    assert home["bands"] == ["2.4", "5"] and home["signal"] == 80 and home["secured"] and home["pip_ok"]
    assert rows[2]["pip_ok"] is False  # 5 GHz only: PIP's radio cannot join it
    assert rows[1]["secured"] is False


def test_other_systems_say_so(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(sys, "platform", "darwin")
    r = scan()
    assert r["available"] is False and r["networks"] == [] and r["error"]


def test_route_answers_without_a_wifi_adapter(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from service.api.routes_device import router
    from service.device import wifi_scan

    def boom(rescan: bool) -> list[dict]:  # type: ignore[type-arg]
        raise OSError("this PC has no Wi-Fi adapter")
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(wifi_scan, "_windows_entries", boom)
    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)
    r = c.get("/api/v1/device/wifi/scan")
    assert r.status_code == 200 and r.json() == {"available": False, "networks": [],
                                                 "error": "this PC has no Wi-Fi adapter"}
    seen: list[bool] = []
    monkeypatch.setattr(wifi_scan, "_windows_entries",
                        lambda rescan: seen.append(rescan) or [{"ssid": "Home", "signal": 70, "band": "2.4", "secured": True}])
    assert c.get("/api/v1/device/wifi/scan?rescan=false").json()["networks"][0]["ssid"] == "Home"
    assert seen == [False]
