"""Connected apps (ADR-042): keys and permissions, pairing, the home-network rules, webhooks and MCP."""
from __future__ import annotations

import hashlib
import hmac
import json
import wave
from pathlib import Path

import httpx
import numpy as np
from fastapi.testclient import TestClient
from service.access.apps import AppKeys, required_scope
from service.access.lan import LocalCA
from service.access.webhooks import event_for, sign
from service.config import Settings
from service.main import create_app
from service.storage.db import Database

REMOTE = ("192.168.1.50", 50000)


def _settings(tmp_path: Path) -> Settings:
    return Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                    pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"))


def _bearer(key: str) -> dict[str, str]:
    return {"authorization": f"Bearer {key}"}


def _wav(path: Path, seconds: float = 1.0) -> Path:
    pcm = (np.sin(np.arange(int(16000 * seconds)) / 8) * 3000).astype("<i2").tobytes()
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(pcm)
    return path


def test_scope_table_keeps_settings_and_device_on_this_pc() -> None:
    assert required_scope("GET", "/api/v1/meetings/m_1") == "meetings:read"
    assert required_scope("POST", "/api/v1/meetings/search") == "meetings:read"
    assert required_scope("POST", "/api/v1/meetings/import") == "meetings:write"
    assert required_scope("POST", "/api/v1/recording/start") == "record"
    assert required_scope("POST", "/api/v1/notes/import") == "record"  # a phone sends a voice note
    assert required_scope("GET", "/api/v1/notes/record") == "record"
    assert required_scope("GET", "/api/v1/notes") == "notes:read"  # a phone lists its recent notes
    assert required_scope("GET", "/api/v1/notes/n_1") == "notes:read"  # and reads one
    for other in ("/api/v1/notes/settings", "/api/v1/notes/items", "/api/v1/notes/mentions", "/api/v1/notes/n_1/children"):
        assert required_scope("GET", other) == "tasks"  # prefs and tasks stay behind "tasks"
    assert required_scope("PATCH", "/api/v1/notes/n_1") == "tasks"  # changing a note too
    assert required_scope("GET", "/api/v1/calendar") == "tasks"
    for closed in ("/api/v1/settings/meetings", "/api/v1/device/wifi", "/api/v1/firmware/update", "/api/v1/apps",
                   "/api/v1/settings/api-key"):
        assert required_scope("GET", closed) is None and required_scope("POST", closed) is None


def test_phones_read_notes_and_tasks_keys_count_as_readers() -> None:
    from service.access.apps import PHONE_SCOPES, AppKey
    assert "notes:read" in PHONE_SCOPES
    assert AppKey("a", "old phone", "phone", ["meetings:read", "tasks"]).allows("notes:read")
    assert not AppKey("b", "old phone", "phone", ["meetings:read", "record"]).allows("notes:read")
    assert not AppKey("c", "phone", "phone", PHONE_SCOPES).allows("tasks")  # reading notes never lets it change them


def test_keys_are_stored_hashed_and_can_be_revoked() -> None:
    db = Database(":memory:")
    db.migrate()
    keys = AppKeys(db)
    app, key = keys.create("Notes app", ["meetings:read"])
    assert key.startswith("pip_") and key not in json.dumps([dict(r) for r in db.query("SELECT * FROM api_keys")])
    assert keys.verify(key) is not None and keys.verify(key + "x") is None
    assert keys.revoke(app["id"]) and keys.verify(key) is None


def test_pairing_code_is_one_time_and_wrong_codes_lock_out() -> None:
    db = Database(":memory:")
    db.migrate()
    keys = AppKeys(db)
    code = keys.pair_code("Pixel")["code"]
    got = keys.redeem(code.lower().replace("-", " "))
    assert got is not None and got[0]["kind"] == "phone" and "record" in got[0]["scopes"]
    assert keys.redeem(code) is None  # used up
    for _ in range(9):
        assert keys.redeem("WRONG-CODE") is None
    try:
        keys.redeem(keys.pair_code("x")["code"])
        raise AssertionError("pairing should be locked")
    except PermissionError:
        pass


def test_guard_rules_for_this_pc_keys_and_other_machines(tmp_path) -> None:  # type: ignore[no-untyped-def]
    s = _settings(tmp_path)
    with TestClient(create_app(s)) as c:
        assert c.get("/api/v1/meetings").status_code == 200  # the desktop app, as before
        assert c.get("/api/v1/meetings", headers={"host": "evil.example"}).status_code == 403  # DNS rebinding
        assert c.post("/api/v1/apps", json={"name": "x", "scopes": ["tasks"]},
                      headers={"origin": "https://evil.example"}).status_code == 403
        read = c.post("/api/v1/apps", json={"name": "Reader", "scopes": ["meetings:read"]}).json()["key"]
        assert c.get("/api/v1/meetings", headers=_bearer(read)).status_code == 200
        r = c.post("/api/v1/meetings/import", headers=_bearer(read))
        assert r.status_code == 403 and "meetings:write" in r.json()["detail"]
        assert c.get("/api/v1/settings/meetings", headers=_bearer(read)).status_code == 403
        assert c.get("/api/v1/apps", headers=_bearer(read)).status_code == 403
        assert c.get("/api/v1/meetings", headers=_bearer("pip_nope")).status_code == 401
        me = c.get("/api/v1/me", headers=_bearer(read)).json()
        assert me["app"]["name"] == "Reader" and me["scopes"] == ["meetings:read"]
        # a tunnel on this PC (tailscale serve) forwards outside callers: they count as remote
        assert c.get("/api/v1/meetings", headers={"x-forwarded-for": "203.0.113.9"}).status_code == 401
        code = c.post("/api/v1/apps/pair-code", json={"name": "My iPhone"}).json()["code"]
    with TestClient(create_app(s), client=REMOTE) as r:
        assert r.get("/api/v1/meetings").status_code == 401
        # the desktop app itself never leaves the PC: the bare address sends a phone to its own page instead
        home = r.get("/", follow_redirects=False)
        assert home.status_code == 302 and home.headers["location"] == "/phone/"
        assert r.get("/settings").status_code == 401 and r.post("/").status_code == 401
        assert r.get("/api/v1/health").status_code == 200
        paired = r.post("/api/v1/pair", json={"code": code, "name": ""}).json()
        assert paired["app"]["name"] == "My iPhone" and paired["key"].startswith("pip_")
        assert r.get("/api/v1/meetings", headers=_bearer(paired["key"])).status_code == 200
        assert r.post("/api/v1/pair", json={"code": code}).status_code == 401  # one time only
        assert r.get("/api/v1/meetings", headers=_bearer(read)).status_code == 200


def test_webhooks_are_signed_and_fire_on_meeting_events(tmp_path) -> None:  # type: ignore[no-untyped-def]
    got: list[httpx.Request] = []
    s = _settings(tmp_path)
    with TestClient(create_app(s)) as c:
        svc = c.app.state.services  # type: ignore[attr-defined]
        svc.webhooks.client = httpx.Client(transport=httpx.MockTransport(lambda rq: got.append(rq) or httpx.Response(204)))
        key = c.post("/api/v1/apps", json={"name": "Hooks", "scopes": ["meetings:read"]}).json()["key"]
        hook = c.post("/api/v1/me/webhooks", json={"url": "https://example.test/pip", "events": ["recording.stopped"]},
                      headers=_bearer(key)).json()
        assert hook["secret"].startswith("whsec_")
        svc._meeting_event("meeting_updated", {"id": "m_1", "status": "TRANSCRIBING", "progress": 0.5})  # no event
        svc._meeting_event("meeting_updated", {"id": "m_1", "status": "QUEUED"})
        svc.webhooks.wait_idle()
        assert len(got) == 1
        body = got[0].content
        assert got[0].headers["x-pip-event"] == "recording.stopped"
        want = "sha256=" + hmac.new(hook["secret"].encode(), body, hashlib.sha256).hexdigest()
        assert got[0].headers["x-pip-signature"] == want == sign(hook["secret"], body)
        assert json.loads(body)["data"] == {"meeting_id": "m_1"}
        listed = c.get("/api/v1/me/webhooks", headers=_bearer(key)).json()["webhooks"]
        assert listed[0]["last_status"] == 204 and "secret" not in listed[0]
    assert event_for({"status": "READY", "progress": 1.0}) == "meeting.transcribed"
    assert event_for({"status": "READY", "summary_status": "READY"}) == "meeting.summarized"
    assert event_for({"status": "READY", "summary_status": "SUMMARIZING"}) is None


def _mcp(c: TestClient, name: str, args: dict, headers: dict | None = None) -> str:  # type: ignore[type-arg]
    r = c.post("/mcp", headers={"accept": "application/json, text/event-stream", **(headers or {})},
               json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}})
    assert r.status_code == 200, r.text
    res = r.json()["result"]
    return "\n".join(x.get("text", "") for x in res["content"]) + ("\n[error]" if res.get("isError") else "")


def test_mcp_tools_use_the_api_and_respect_the_key(tmp_path) -> None:  # type: ignore[no-untyped-def]
    s = _settings(tmp_path)
    with TestClient(create_app(s)) as c:
        r = c.post("/mcp", headers={"accept": "application/json, text/event-stream"},
                   json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        names = {t["name"] for t in r.json()["result"]["tools"]}
        assert {"list_meetings", "get_meeting", "search_meetings", "ask_meetings", "import_audio",
                "start_recording", "stop_recording", "get_today"} <= names
        assert _mcp(c, "list_meetings", {}) == "No meetings yet."
        wav = _wav(tmp_path / "standup.wav")
        assert "Imported as meeting" in _mcp(c, "import_audio", {"path": str(wav), "title": "Standup"})
        assert "Standup" in _mcp(c, "list_meetings", {})
        reader = c.post("/api/v1/apps", json={"name": "Reader", "scopes": ["meetings:read"]}).json()["key"]
        out = _mcp(c, "import_audio", {"path": str(wav)}, _bearer(reader))
        assert "[error]" in out and "meetings:write" in out
        assert "Standup" in _mcp(c, "list_meetings", {}, _bearer(reader))
    with TestClient(create_app(s), client=REMOTE) as r:
        assert r.post("/mcp", json={}).status_code == 401  # MCP from the network needs a key


def test_mcp_today_and_action_items_match_the_api(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Audit: get_today read `task`/`text`/`DONE` (the API says active_task/title/COMPLETED), list_action_items kept
    only statuses the API never uses (so it always said "No open action items") and update_action_item sent
    statuses the route refuses (open/done/dropped vs new/dismissed + done)."""
    s = _settings(tmp_path)
    with TestClient(create_app(s)) as c:
        tid = c.post("/api/v1/tasks", json={"title": "Water the plants", "target_date": "2026-12-08"}).json()["id"]
        c.post(f"/api/v1/tasks/{tid}/activate")
        today = _mcp(c, "get_today", {})
        assert "Focus: Water the plants" in today and "  [ ] " in today and "None" not in today
        svcs = c.app.state.services  # type: ignore[attr-defined]
        mid = svcs.meetings.repo.create("Garden club", "2026-11-24T15:00:00Z", "UTC", "", status="READY")
        svcs.meetings._save_summary(mid, {"title": "Garden club", "summary": "Seeds.", "decisions": [], "topics": [],
                                          "action_items": [{"task": "Order the seeds", "owner": "Sam", "due": None}]},
                                    "local/test")
        assert "Order the seeds" in _mcp(c, "list_action_items", {})
        assert _mcp(c, "update_action_item", {"meeting_id": mid, "index": 0, "status": "done"}) == "Updated."
        assert _mcp(c, "list_action_items", {}) == "No open action items."
        assert _mcp(c, "update_action_item", {"meeting_id": mid, "index": 0, "status": "open"}) == "Updated."
        assert "Order the seeds" in _mcp(c, "list_action_items", {})
        assert _mcp(c, "update_action_item", {"meeting_id": mid, "index": 0, "status": "dropped"}) == "Updated."
        assert c.get("/api/v1/meetings/actions").json()["items"][0]["status"] == "dismissed"


def test_a_key_can_ask_about_the_day_but_never_read_or_add_to_saved_chats(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Audit: /agenda/ask (scope "tasks") read the history of any chat_id into its prompt and appended to it, though
    chats are closed to connected apps' keys (as /meetings/ask already enforced)."""
    from tests.support.fake_ollama import FakeOllama

    ollama = FakeOllama(models=["gemma4:e4b"])
    s = _settings(tmp_path).model_copy(update={"pip_local_ai_url": ollama.url})
    try:
        with TestClient(create_app(s)) as c:
            cid = c.app.state.services.chats.append(None, [  # type: ignore[attr-defined]
                {"who": "you", "text": "Where is the spare key?"}, {"who": "pip", "text": "Under the blue pot."}],
                title="Spare key")
            key = c.post("/api/v1/apps", json={"name": "Planner", "scopes": ["tasks"]}).json()["key"]
            r = c.post("/api/v1/agenda/ask", json={"question": "What's on today?", "chat_id": cid, "save": True},
                       headers=_bearer(key))
            assert r.status_code == 200 and "chat_id" not in r.json()
            assert "blue pot" not in json.dumps(ollama.chats[-1])  # nothing of the saved chat reached the model
            assert len(c.get(f"/api/v1/chats/{cid}").json()["lines"]) == 2  # and nothing was added to it
    finally:
        ollama.close()


def test_local_ca_is_name_constrained_and_covers_the_addresses(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from cryptography import x509

    ca = LocalCA(tmp_path / "certs")
    crt, _ = ca.ensure(["192.168.1.20"])
    root = x509.load_pem_x509_certificate(ca.ca_crt.read_bytes())
    nc = root.extensions.get_extension_for_class(x509.NameConstraints)
    assert nc.critical and any(str(n.value) == "192.168.0.0/16" for n in nc.value.permitted_subtrees)
    leaf = x509.load_pem_x509_certificate(crt.read_bytes())
    ips = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.IPAddress)
    assert [str(i) for i in ips] == ["192.168.1.20"]
    before = crt.read_bytes()
    ca.ensure(["192.168.1.20"])
    assert crt.read_bytes() == before  # same addresses: kept
    ca.ensure(["192.168.1.20", "10.0.0.5"])
    assert crt.read_bytes() != before  # a new address: re-made, same CA


def test_a_very_long_computer_name_still_gets_a_certificate(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """A certificate's common name holds 64 characters; a longer computer name used to break pairing a phone."""
    from cryptography import x509

    name = "a-very-long-computer-name-01." + "department-of-long-names." * 2 + "example.org"
    monkeypatch.setattr("service.access.lan.hostname", lambda: name)
    crt, _ = LocalCA(tmp_path / "certs").ensure(["192.168.1.20"])
    leaf = x509.load_pem_x509_certificate(crt.read_bytes())
    san = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert len(name) > 64 and name in san.get_values_for_type(x509.DNSName)  # the full name is still covered


def test_setup_wizard_state_and_pairing_qr(tmp_path) -> None:  # type: ignore[no-untyped-def]
    with TestClient(create_app(_settings(tmp_path))) as c:
        st = c.get("/api/v1/setup").json()
        assert st["done"] is False and st["pip"]["connected"] is False and st["kimi_key"] is False
        assert c.put("/api/v1/setup", json={"done": True, "record_with": ["pc", "phone", "nonsense"]}).json()["done"]
        st = c.get("/api/v1/setup").json()
        assert st["done"] and st["record_with"] == ["pc", "phone"]
        svg = c.get("/api/v1/apps/qr.svg", params={"text": "https://192.168.1.20:18424/phone/#pair=ABCD2345"})
        assert svg.status_code == 200 and svg.text.startswith("<svg") and svg.headers["content-type"].startswith("image/svg")
        key = c.post("/api/v1/apps", json={"name": "x", "scopes": ["meetings:read"]}).json()["key"]
        assert c.get("/api/v1/apps/qr.svg", params={"text": "x"}, headers=_bearer(key)).status_code == 403  # PC only
        assert c.get("/api/v1/setup", headers=_bearer(key)).status_code == 403


def test_pairing_reply_names_the_pc_and_cross_origin_calls_need_a_key(tmp_path) -> None:  # type: ignore[no-untyped-def]
    s = _settings(tmp_path)
    with TestClient(create_app(s)) as c:
        code = c.post("/api/v1/apps/pair-code", json={"name": "Pixel"}).json()["code"]
        c.app.state.services.lan.stop()  # type: ignore[attr-defined]
    with TestClient(create_app(s), client=REMOTE) as r:
        got = r.post("/api/v1/pair", json={"code": code}).json()
        addr = got["addresses"]
        assert addr["name"].endswith(".local") and addr["urls"][0] == f"https://{addr['name']}:{addr['port']}"
        # the phone page opened from an old IP calls the PC by its .local name: the preflight is answered...
        pre = r.options("/api/v1/meetings", headers={"origin": "https://192.168.1.20:18424", "access-control-request-method": "GET",
                                                     "access-control-request-headers": "authorization"})
        assert pre.status_code == 200 and pre.headers["access-control-allow-origin"] == "*"
        # ...the call itself works with the key, and still not without it
        ok = r.get("/api/v1/meetings", headers={**_bearer(got["key"]), "origin": "https://192.168.1.20:18424"})
        assert ok.status_code == 200 and ok.headers["access-control-allow-origin"] == "*"
        assert r.get("/api/v1/meetings", headers={"origin": "https://192.168.1.20:18424"}).status_code == 401
    with TestClient(create_app(s)) as c:  # this PC, keyless, from another web site: still refused
        assert c.get("/api/v1/meetings", headers={"origin": "https://evil.example"}).status_code == 403
