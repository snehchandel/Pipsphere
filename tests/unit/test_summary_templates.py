"""Summary formats (meetings/templates.py): built-ins incl. PIP's standard one, the user's own, the template step,
changing a meeting's format, and the API."""
from __future__ import annotations

import time

import numpy as np
from fastapi.testclient import TestClient
from service.config import Settings
from service.main import create_app
from service.meetings import templates as tpl
from service.meetings.service import wav_header

from tests.support.fake_ollama import SUMMARY, FakeOllama
from tests.support.meeting_audio import ScriptedSegmentsSTT


class OneShot:
    def __init__(self, reply: dict) -> None:  # type: ignore[type-arg]
        self.reply = reply
        self.calls: list[tuple[str, str, dict]] = []  # type: ignore[type-arg]

    def chat_json(self, system, user, schema, purpose, max_out=1200, num_ctx=8192, think=False):  # type: ignore[no-untyped-def]
        self.calls.append((system, user, schema))
        return self.reply


def test_builtins_include_pip_standard_and_are_valid(tmp_path) -> None:  # type: ignore[no-untyped-def]
    t = tpl.Templates(tmp_path / "templates")
    ids = [x.id for x in t.all()]
    assert ids[0] == "pip" and {"standup", "one_on_one", "project_sync", "retro", "client_call", "brainstorm",
                                "webinar", "lecture"} <= set(ids)
    assert t.get(None).id == "pip" and t.get("nope").id == "pip"
    for x in t.all()[1:]:
        assert x.sections and all(s.format in tpl.FORMATS for s in x.sections)


def test_user_templates_are_saved_validated_and_deleted(tmp_path) -> None:  # type: ignore[no-untyped-def]
    t = tpl.Templates(tmp_path / "templates")
    mine = t.save({"name": "Board meeting", "description": "For the board",
                   "sections": [{"title": "Votes", "instruction": "Every vote and its result.", "format": "table"}]})
    assert mine.id == "board_meeting" and mine.sections[0].format == "list" and not mine.builtin
    assert t.get("board_meeting").name == "Board meeting"
    (tmp_path / "templates" / "broken.json").write_text("{not json", encoding="utf-8")
    assert "broken" not in [x.id for x in t.all()]  # a bad file is skipped, not fatal
    for bad in ({"name": "x"}, {"name": "Ok name", "sections": []}, {"name": "PIP", "id": "pip",
                                                                     "sections": [{"title": "A b", "instruction": "Write things"}]}):
        try:
            t.save(bad)
            raise AssertionError(f"accepted {bad}")
        except ValueError:
            pass
    assert t.delete("board_meeting") and not t.delete("standup")  # built-ins can't be deleted


def test_template_step_adds_sections_and_standard_removes_them() -> None:
    llm = OneShot({"s1": ["Sam: sent the deck"], "s2": [" - Budget numbers late", "none"], "s3": []})
    standup = tpl.BUILTIN[1]
    out = tpl.apply(llm, standup, dict(SUMMARY), "[00:02] Sam: I sent the deck.")
    assert out["template"] == "standup" and [s["title"] for s in out["sections"]] == ["Per person", "Blockers", "Follow-ups"]
    assert out["sections"][1]["content"] == ["Budget numbers late"]  # bullets and "none" cleaned up
    assert out["action_items"] == SUMMARY["action_items"]  # the standard fields stay (calendar, graph, search)
    system, user, schema = llm.calls[0]
    assert "Daily stand-up" in system and "Transcript:" in user and schema["properties"]["s1"]["type"] == "array"
    back = tpl.apply(llm, tpl.BUILTIN[0], out, "")
    assert back["template"] == "pip" and "sections" not in back and len(llm.calls) == 1  # no AI call needed


def test_meeting_summary_uses_the_chosen_format_and_can_change_it(tmp_path) -> None:  # type: ignore[no-untyped-def]
    ollama = FakeOllama()
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"),
                 pip_local_ai_url=ollama.url)
    with TestClient(create_app(s)) as c:
        svcs = c.app.state.services  # type: ignore[attr-defined]
        listed = c.get("/api/v1/meetings/templates").json()
        assert listed["default"] == "pip" and listed["templates"][0]["name"] == "PIP standard"
        assert c.put("/api/v1/settings/meetings", json={"summary_template": "standup"}).json()["summary_template"] == "standup"
        assert c.put("/api/v1/settings/meetings", json={"summary_template": "nope"}).status_code == 404
        svcs.meetings.stt = ScriptedSegmentsSTT([(0.0, 2.0, "Yesterday I sent the deck."), (2.2, 4.0, "Blocked on budget.")])
        pcm = (np.random.default_rng(1).normal(0, 2000, 16000 * 5)).astype("<i2").tobytes()
        mid = c.post("/api/v1/meetings/import?filename=s.wav&title=Standup", content=wav_header(len(pcm)) + pcm).json()["id"]
        assert svcs.meetings.wait_idle(30)
        assert c.post(f"/api/v1/meetings/{mid}/summarize").json()["queued"]  # summaries start only when asked
        assert svcs.meetings.wait_idle(30)
        m = c.get(f"/api/v1/meetings/{mid}").json()
        assert m["summary"]["template"] == "standup" and m["summary"]["sections"][0]["title"] == "Per person"
        assert "Per person" in c.get(f"/api/v1/meetings/{mid}/export?format=md").text
        n = len(ollama.chats)
        assert c.put(f"/api/v1/meetings/{mid}/template", json={"template": "pip"}).json()["queued"]
        assert svcs.meetings.wait_idle(30)
        m = c.get(f"/api/v1/meetings/{mid}").json()
        assert m["summary"]["template"] == "pip" and "sections" not in m["summary"] and len(ollama.chats) == n
        assert c.put(f"/api/v1/meetings/{mid}/template", json={"template": "retro"}).json()["queued"]
        deadline = time.monotonic() + 30
        while svcs.meetings.repo.get(mid)["summary"].get("template") != "retro" and time.monotonic() < deadline:
            time.sleep(0.05)
        m = c.get(f"/api/v1/meetings/{mid}").json()
        assert m["summary"]["template"] == "retro" and len(ollama.chats) == n + 1  # only the format step ran
        assert m["summary"]["action_items"][0]["task"] == "Send the Q3 budget"
        made = c.post("/api/v1/meetings/templates", json={"name": "Team weekly", "sections": [
            {"title": "Wins", "instruction": "What went well this week."}]}).json()
        assert made["id"] == "team_weekly" and any(t["id"] == "team_weekly"
                                                   for t in c.get("/api/v1/meetings/templates").json()["templates"])
        assert c.delete("/api/v1/meetings/templates/standup").status_code == 404
    ollama.close()
