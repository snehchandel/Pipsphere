"""The Reminders page's data: GET /reminders lists every reminder (done ones too) with its note, folder and tags, and
the page's editor changes them through the existing routes."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from service.config import Settings
from service.main import create_app

TZ = ZoneInfo("America/Toronto")


def _client(tmp_path: Path) -> TestClient:
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"))
    return TestClient(create_app(s))


def test_reminders_list_carries_tags_note_folder_and_done(tmp_path) -> None:  # type: ignore[no-untyped-def]
    with _client(tmp_path) as c:
        local = datetime.now(TZ).replace(hour=21, minute=30, second=0, microsecond=0).replace(tzinfo=None)
        rid = c.post("/api/v1/reminders", json={"title": "Water the ferns", "due_local": local.isoformat(),
                                                "note": "The big pot too", "tags": ["Garden"]}).json()["id"]
        other = c.post("/api/v1/reminders", json={"title": "Return the library book",
                                                  "due_local": local.isoformat()}).json()["id"]
        folder = c.post("/api/v1/folders", json={"name": "Home"}).json()["id"]
        assert c.patch(f"/api/v1/reminders/{rid}", json={"folder_id": folder}).status_code == 200
        r = c.put("/api/v1/tags/item", json={"kind": "reminder", "id": other, "names": ["Errands", "Town"]})
        assert r.status_code == 200, r.text
        c.patch(f"/api/v1/reminders/{other}", json={"done": True})
        rows = {r["id"]: r for r in c.get("/api/v1/reminders").json()}
    assert rows[rid]["note"] == "The big pot too" and rows[rid]["folder_id"] == folder
    assert [t["name"] for t in rows[rid]["tags"]] == ["Garden"]
    assert rows[other]["done"] == 1 and [t["name"] for t in rows[other]["tags"]] == ["Errands", "Town"]
