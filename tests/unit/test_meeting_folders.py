"""Meetings in folders, and questions kept to one folder (ADR-076): nothing of another folder is searched, read,
offered after "@" or named as a later decision. Every person and topic here is fictional."""
from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from service.config import Settings
from service.main import create_app

from tests.support.fake_ollama import FakeOllama

API = "/api/v1"


def _meeting(svc: Any, title: str, day: str, said: str, who: str, decisions: list[str]) -> str:
    mid = svc.repo.create(title, f"{day}T15:00:00Z", "America/Toronto", "", status="READY")
    svc.repo.replace_transcript(mid, [{"start_s": 0.0, "end_s": 4.0, "text": said, "speaker_key": "S1"}],
                                [{"key": "S1", "name": who}])
    svc.repo.update(mid, duration_s=5.0, summary_json=json.dumps(
        {"title": title, "summary": said, "decisions": decisions, "action_items": [], "topics": ["Kitchen budget"]}))
    svc.touched(mid)
    return str(mid)


@pytest.fixture
def app(tmp_path: Path) -> Iterator[tuple[TestClient, FakeOllama, dict[str, str]]]:
    ollama = FakeOllama()
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False, pip_stt_preload=False,
                 pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"), pip_local_ai_url=ollama.url)
    with TestClient(create_app(s)) as c:
        m = c.app.state.services.meetings  # type: ignore[attr-defined]
        ids = {"work": _meeting(m, "Kitchen plan 1", "2026-11-10", "The budget for the canteen kitchen is 900.", "Ana",
                                ["Send the kitchen budget on Tuesdays"]),
               "home": _meeting(m, "Kitchen plan 2", "2026-11-17", "Our budget for the cottage kitchen is 4000.", "Lee",
                                ["Send the kitchen budget on Fridays"]),
               "loose": _meeting(m, "Choir", "2026-11-18", "The choir budget is small.", "Bo", [])}
        ids["Work"] = c.post(f"{API}/folders", json={"name": "Work"}).json()["id"]
        ids["Personal"] = c.post(f"{API}/folders", json={"name": "Personal"}).json()["id"]
        assert c.put(f"{API}/meetings/folder", json={"ids": [ids["work"]], "folder_id": ids["Work"]}).json() == {"moved": 1}
        assert c.put(f"{API}/meetings/folder", json={"ids": [ids["home"]], "folder_id": ids["Personal"]}).status_code == 200
        yield c, ollama, ids
    ollama.close()


def test_folders_hold_meetings(app) -> None:  # type: ignore[no-untyped-def]
    c, _, ids = app
    where = {m["id"]: m["folder_id"] for m in c.get(f"{API}/meetings").json()["meetings"]}
    assert where == {ids["work"]: ids["Work"], ids["home"]: ids["Personal"], ids["loose"]: None}
    counts = {f["name"]: f["counts"]["meetings"] for f in c.get(f"{API}/folders").json()["folders"]}
    assert counts["Work"] == 1 and counts["Personal"] == 1
    assert [m["id"] for m in c.get(f"{API}/folders/{ids['Work']}").json()["meetings"]] == [ids["work"]]
    assert c.put(f"{API}/meetings/folder", json={"ids": [ids["work"]], "folder_id": "nope"}).status_code == 404
    # out of its folder; then the folder is deleted and its meeting stays
    c.put(f"{API}/meetings/folder", json={"ids": [ids["work"]], "folder_id": None})
    c.delete(f"{API}/folders/{ids['Personal']}")
    assert all(m["folder_id"] is None for m in c.get(f"{API}/meetings").json()["meetings"])


def test_a_question_never_leaves_its_folder(app) -> None:  # type: ignore[no-untyped-def]
    c, ollama, ids = app

    def ask(q: str, **kw: Any) -> tuple[dict[str, Any], str]:
        ollama.chats.clear()
        r = c.post(f"{API}/meetings/ask", json={"question": q, **kw})
        assert r.status_code == 200, r.text
        return r.json(), json.dumps([x["messages"] for x in ollama.chats])

    out, sent = ask("What is the kitchen budget?", folder=ids["Work"], save=True)
    assert "canteen" in sent and not any(w in sent for w in ("cottage", "Lee", "choir", "Fridays"))
    assert {s["meeting_id"] for s in out["sources"]} == {ids["work"]}
    # the conversation keeps its folder, whatever the next call says
    _, sent = ask("And what did we decide about the kitchen budget?", chat_id=out["chat_id"], folder=ids["Personal"])
    assert "canteen" in sent and "cottage" not in sent and "Fridays" not in sent
    assert c.get(f"{API}/chats/{out['chat_id']}").json()["folder"] == ids["Work"]
    _, sent = ask("What is the kitchen budget?", folder="personal")  # by name too (MCP)
    assert "cottage" in sent and "canteen" not in sent
    _, sent = ask("What is the budget?", folder="none")  # the meetings in no folder
    assert "choir" in sent and "canteen" not in sent and "cottage" not in sent
    _, sent = ask("What is the kitchen budget?")  # no folder: every meeting, as before
    assert "canteen" in sent and "cottage" in sent
    # a deleted folder is an error, never a search through everything
    c.delete(f"{API}/folders/{ids['Work']}")
    assert c.post(f"{API}/meetings/ask", json={"question": "And now?", "chat_id": out["chat_id"]}).status_code == 404


def test_search_mentions_and_graph_keep_to_the_folder(app) -> None:  # type: ignore[no-untyped-def]
    c, _, ids = app
    f = {"folder": ids["Work"]}
    assert {h["meeting_id"] for h in c.get(f"{API}/meetings/search", params={"q": "budget", **f}).json()["hits"]} == {ids["work"]}
    # every word is only in another folder's meeting: the folder's own partial match is still found
    hits = c.get(f"{API}/meetings/search", params={"q": "cottage budget", **f}).json()["hits"]
    assert {h["meeting_id"] for h in hits} == {ids["work"]}
    at = c.get(f"{API}/meetings/mentions", params=f).json()
    assert [p["name"] for p in at["people"]] == ["Ana"] and [m["id"] for m in at["meetings"]] == [ids["work"]]
    nodes = c.get(f"{API}/meetings/graph", params=f).json()["nodes"]
    assert {n["meeting_id"] for n in nodes if n["kind"] == "meeting"} == {ids["work"]}
    assert c.get(f"{API}/meetings/graph", params={"folder": "nope"}).status_code == 404
