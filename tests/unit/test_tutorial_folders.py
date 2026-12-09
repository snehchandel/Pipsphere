"""The Tutorial folder in Notes (written once) and folder colours."""
from __future__ import annotations

from fastapi.testclient import TestClient
from service.config import Settings
from service.main import create_app
from service.notes.store import NoteStore
from service.notes.tutorial import FOLDER, PAGES, seed_tutorial
from service.storage.db import Database


def test_tutorial_is_written_once_and_deleting_it_is_final(tmp_path) -> None:  # type: ignore[no-untyped-def]
    db = Database(str(tmp_path / "t.db"))
    store = NoteStore(db)
    assert seed_tutorial(db, store)
    folder = next(f for f in store.folders() if f["name"] == FOLDER)
    titles = {n["title"] for n in store.notes(folder["id"])}
    assert titles == {"Start here"} | {t for t, _, _ in PAGES}
    start = next(n for n in store.notes(folder["id"]) if n["title"] == "Start here")
    assert start["starred"] == 1
    assert store.get(start["id"])["body_md"].count("[[") == len(PAGES)  # links every tab's page
    assert store.find("Cut in half")  # searchable
    for n in store.notes(folder["id"]):
        store.delete(n["id"])
    assert not seed_tutorial(db, store)
    assert not store.notes(folder["id"])


def test_folder_color_route(tmp_path) -> None:  # type: ignore[no-untyped-def]
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"))
    with TestClient(create_app(s)) as c:
        assert not c.get("/api/v1/notes").json()["folders"]  # tests run without the Tutorial
        fid = c.post("/api/v1/folders", json={"name": "Garden"}).json()["id"]
        assert c.patch(f"/api/v1/folders/{fid}", json={"color": "green"}).status_code == 200
        assert c.get("/api/v1/notes").json()["folders"][0]["color"] == "green"
        assert c.patch(f"/api/v1/folders/{fid}", json={"color": "plaid"}).status_code == 422
        assert c.patch(f"/api/v1/folders/{fid}", json={"name": "Yard"}).status_code == 200
        f = c.get("/api/v1/notes").json()["folders"][0]
        assert f["name"] == "Yard" and f["color"] == "green"
        c.patch(f"/api/v1/folders/{fid}", json={"color": "none"})
        assert c.get("/api/v1/notes").json()["folders"][0]["color"] is None
        assert c.patch("/api/v1/folders/nope", json={"color": "red"}).status_code == 404
