"""The chat list under Recent (service/chats.py): Ask Pipsphere conversations and day readouts in one place on the PC."""
from __future__ import annotations

import json

from fastapi.testclient import TestClient
from service.chats import ChatStore
from service.config import Settings
from service.main import create_app
from service.storage.db import Database

from tests.support.fake_ollama import FakeOllama


def test_chats_keep_their_lines_and_a_removed_chat_never_comes_back() -> None:
    events: list[str] = []
    store = ChatStore(Database(":memory:"), lambda kind, data: events.append(kind))
    cid = store.append(None, [{"who": "you", "text": "What's next?"}, {"who": "pip", "text": "The dentist at 3."}],
                       title="What's next?")
    store.append(cid, [{"who": "you", "text": "And after?"}, {"who": "pip", "text": "Nothing.", "engine": "kimi"}])
    chat = store.get(cid)
    assert chat is not None and [ln["text"] for ln in chat["lines"]] == ["What's next?", "The dentist at 3.",
                                                                       "And after?", "Nothing."]
    assert chat["lines"][3]["engine"] == "kimi" and events.count("chats_updated") == 2
    assert store.put("day:2026-12-07T08:00:00+00:00", "day", "Your day · Dec 7", [{"who": "pip", "text": "Hi."}])
    assert [c["kind"] for c in store.list()] == ["day", "ask"]
    store.delete("day:2026-12-07T08:00:00+00:00")
    # the readout ends a moment later and is saved again: it stays removed
    assert not store.put("day:2026-12-07T08:00:00+00:00", "day", "Your day", [{"who": "pip", "text": "Bye."}])
    assert [c["id"] for c in store.list()] == [cid]
    # a removed chat can't be continued: the next question starts a new one
    store.delete(cid)
    assert store.append(cid, [{"who": "you", "text": "Hello"}], title="Hello") != cid


def test_ask_saves_a_conversation_and_a_follow_up_carries_it(tmp_path) -> None:  # type: ignore[no-untyped-def]
    ollama = FakeOllama(models=["gemma4:e4b"])
    old = tmp_path / "day_chats.json"  # an earlier version's readouts beside the database
    old.write_text(json.dumps({"chats": [{"id": "day:old", "title": "Your day · Dec 1", "at": "2026-12-01T08:00:00",
                                          "kind": "day", "lines": [{"who": "pip", "text": "Good morning."}]}],
                               "forgotten": ["day:gone"]}), encoding="utf-8")
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"),
                 pip_local_ai_url=ollama.url)
    try:
        with TestClient(create_app(s)) as c:
            assert [x["id"] for x in c.get("/api/v1/chats").json()["chats"]] == ["day:old"]
            assert not old.exists() and (tmp_path / "day_chats.imported.json").exists()
            # a connected app's question (no save) leaves nothing behind
            assert "chat_id" not in c.post("/api/v1/agenda/ask", json={"question": "What's coming up?"}).json()
            first = c.post("/api/v1/agenda/ask", json={"question": "What's coming up?", "save": True}).json()
            cid = first["chat_id"]
            again = c.post("/api/v1/agenda/ask", json={"question": "And tomorrow?", "chat_id": cid}).json()
            assert again["chat_id"] == cid
            asked = ollama.chats
            assert "Conversation so far" in asked[-1]["messages"][-1]["content"]
            assert "What's coming up?" in asked[-1]["messages"][-1]["content"]
            chat = c.get(f"/api/v1/chats/{cid}").json()
            assert [ln["who"] for ln in chat["lines"]] == ["you", "pip", "you", "pip"]
            assert chat["title"] == "What's coming up?" and chat["lines"][1]["engine"] == "local/gemma4:e4b"
            # the browser-only list of an earlier version moves in once; removed ones stay removed
            r = c.post("/api/v1/chats/import", json={"chats": [
                {"id": "ask:1", "kind": "ask", "title": "Lunch?", "lines": [{"who": "you", "text": "Lunch?"}]},
                {"id": "day:gone", "kind": "day", "title": "Your day", "lines": [{"who": "pip", "text": "Hi"}]}],
                "removed": []}).json()
            assert r["imported"] == 1
            ids = [x["id"] for x in c.get("/api/v1/chats").json()["chats"]]
            assert set(ids) == {cid, "day:old", "ask:1"}
            assert c.delete(f"/api/v1/chats/{cid}").status_code == 200
            assert c.get(f"/api/v1/chats/{cid}").status_code == 404
    finally:
        ollama.close()
