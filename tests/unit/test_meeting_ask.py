"""Questions about meetings (ADR-053): one scope, retrieval for local AI within a budget sized to its context, the
whole relevant meetings for Kimi, citations, and the chat saved under Recent."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from service.chats import ChatStore
from service.config import Settings
from service.main import create_app
from service.meetings import ask as ask_mod
from service.meetings.local_ai import LocalAIError
from service.meetings.service import MeetingService

from tests.support.fake_ollama import FakeOllama
from tests.support.meeting_audio import ScriptedSegmentsSTT

TODAY = date(2026, 11, 26)  # a Thursday


class Recorder:  # test double for the model call: records (system, user), answers with a citation
    def __init__(self, answer: str = "Sam sends it [Budget chat @ 00:05].", fail_first: str = "") -> None:
        self.calls: list[tuple[str, str]] = []
        self.answer = answer
        self.fail_first = fail_first

    def __call__(self, system: str, user: str) -> str:
        self.calls.append((system, user))
        if self.fail_first and len(self.calls) == 1:
            raise LocalAIError(self.fail_first)
        return self.answer


def _svc(manager, tmp_path: Path) -> MeetingService:  # type: ignore[no-untyped-def]
    return MeetingService(manager, tmp_path, "small.en", lambda k, p: None, local_ai=None,
                          stt=ScriptedSegmentsSTT([(0.0, 0.9, "Hello there.")]))  # type: ignore[arg-type]


def _meeting(svc: MeetingService, title: str, lines: list[tuple[str, str]], day: str = "2026-11-24",
             summary: dict[str, Any] | None = None, gap: float = 5.0) -> str:
    mid = svc.repo.create(title, f"{day}T15:00:00Z", "America/Toronto", "", status="READY")
    names = list(dict.fromkeys(n for n, _ in lines))
    segs = [{"start_s": i * gap, "end_s": i * gap + gap - 0.5, "text": t, "speaker_key": f"S{names.index(n) + 1}"}
            for i, (n, t) in enumerate(lines)]
    svc.repo.replace_transcript(mid, segs, [{"key": f"S{i + 1}", "name": n} for i, n in enumerate(names)])
    svc.repo.update(mid, duration_s=len(lines) * gap, **({"summary_json": json.dumps(summary)} if summary else {}))
    svc.touched(mid)
    return mid


def _hour(topic: str, n: int = 720) -> list[tuple[str, str]]:
    """~1 hour of talk (n turns, ~170 characters each) that keeps coming back to `topic` and the budget."""
    talk = f"so about {topic}, the budget and the roadmap, we should check the numbers again before the review"
    return [(("Ana", "Sam", "Lee")[i % 3], f"Turn {i}: {talk} {i % 17}.") for i in range(n)]


def test_retrieval_routes_to_the_meetings_and_passages_that_match(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    svc = _svc(manager, tmp_path)
    budget = _meeting(svc, "Budget chat", [("Ana", "Hello."), ("Sam", "I'll send the Q3 budget by Friday."),
                                           ("Ana", "Great.")] + [("Lee", "Unrelated weather talk."), ("Bo", "Yes.")] * 40)
    garden = _meeting(svc, "Garden club", [("Bo", "The tomatoes need more sun this year.")] * 3)
    r = ask_mod.retrieve(svc.repo, "Who sends the Q3 budget?", today=TODAY)
    assert [m["id"] for m in r.meetings] == [budget] and r.found
    w = r.windows[budget]
    # the matching turn grown with its neighbours, not the whole meeting
    assert "I'll send the Q3 budget by Friday." in w[0]["text"] and w[0]["text"].count("weather") < 10
    user, read, _ = ask_mod.build_prompt(r, "Who sends the Q3 budget?", None)
    assert "## Budget chat (recorded 2026-11-24)" in user and "tomatoes" not in user
    assert read[0]["meeting_id"] == budget and read[0]["at"] == "00:00"
    # the question comes last, after the material (a stable prefix for Ollama's KV cache)
    assert user.startswith("Material:\n") and user.rstrip().endswith("Question: Who sends the Q3 budget?")
    # nothing matches and nothing to route by: no meetings, so no model call
    assert ask_mod.retrieve(svc.repo, "Any zebra migration news?", today=TODAY).meetings == []
    assert garden


def test_date_words_and_follow_ups_rewrite_the_question(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    svc = _svc(manager, tmp_path)
    old = _meeting(svc, "Weekly sync", [("Ana", "We decided to ship the beta.")], day="2026-11-18",
                   summary={"summary": "Beta ships.", "decisions": ["Ship the beta"]})
    new = _meeting(svc, "Weekly sync", [("Ana", "We decided to pause the beta.")], day="2026-11-25",
                   summary={"summary": "Beta paused.", "decisions": ["Pause the beta"]})
    assert ask_mod.dates_asked("what happened yesterday?", TODAY) == (date(2026, 11, 25),) * 2
    assert ask_mod.dates_asked("last week's decisions", TODAY) == (date(2026, 11, 16), date(2026, 11, 22))
    assert ask_mod.dates_asked("on Monday", TODAY) == (date(2026, 11, 23),) * 2
    assert ask_mod.dates_asked("the Nov 18 call", TODAY) == (date(2026, 11, 18),) * 2
    # "yesterday" + an outcome word, no other word: yesterday's meeting, by its notes
    r = ask_mod.retrieve(svc.repo, "What did we decide yesterday?", today=TODAY)
    assert [m["id"] for m in r.meetings] == [new] and r.outcome
    # two meetings with one title are told apart by their date, in the prompt and in the citations
    r = ask_mod.retrieve(svc.repo, "beta", today=TODAY)
    assert set(r.labels.values()) == {"Weekly sync (2026-11-18)", "Weekly sync (2026-11-25)"}
    _, read, _ = ask_mod.build_prompt(r, "beta", None)
    out = ask_mod.cited_sources(svc.repo, "It was paused [Weekly sync (2026-11-25) @ 00:00].", read)
    assert [(s["meeting_id"], s["at"]) for s in out] == [(new, "00:00")]
    # a follow-up with no word of its own borrows the last question's words and the meetings its answer cited
    hist = [{"question": "What happened to the beta?", "answer": "Paused [Weekly sync (2026-11-25) @ 00:00]."}]
    assert ask_mod.follow_up("And who owns that?") and not ask_mod.follow_up("Who owns the beta launch plan?")
    r = ask_mod.retrieve(svc.repo, "And who owns that?", hist, today=TODAY)
    assert r.meetings[0]["id"] == new and old in [m["id"] for m in r.meetings]


@pytest.mark.parametrize("num_ctx", [4096, 8192, 16384])
def test_a_long_multi_meeting_corpus_never_exceeds_the_budget(manager, tmp_path, num_ctx: int) -> None:  # type: ignore[no-untyped-def]
    svc = _svc(manager, tmp_path)
    topics = ["hiring", "pricing", "the launch", "the office move", "security", "support", "the roadmap", "travel"]
    for i, topic in enumerate(topics):  # 8 one-hour meetings, ~120k characters each, all about the budget
        _meeting(svc, f"Planning {i}", _hour(topic), day=f"2026-11-{10 + i:02d}",
                 summary={"summary": f"Talked about {topic} and the budget. " * 20,
                          "decisions": [f"Decision {k} on {topic}" for k in range(12)],
                          "action_items": [{"task": f"Follow up {k} on {topic}", "owner": "Sam"} for k in range(12)],
                          "key_points": [f"Point {k} about {topic}" for k in range(12)]})
    history = [{"question": "What did we say about the budget? " * 8, "answer": "A long answer. " * 200}] * 6
    budget = ask_mod.prompt_budget(num_ctx)
    for q, h in (("What did we say about the budget and the roadmap?", None),
                 ("What were the takeaways about pricing?", history),
                 ("And who owns that?", history),
                 ("Summarise last week's meetings", history)):
        llm = Recorder()
        out = ask_mod.ask(svc.repo, llm, q, h, num_ctx=num_ctx, today=TODAY)
        system, user = llm.calls[-1]
        tokens = ask_mod.est_tokens(system) + ask_mod.est_tokens(user)
        assert tokens <= budget and out["prompt_tokens"] == tokens, (q, tokens, budget)
        if q.startswith("What did we say") and num_ctx <= 8192:
            assert tokens > 0.8 * budget  # eight relevant hours: the budget, not the material, is the limit
        # even a tokenizer at 2.5 characters a token (worse than any measured) fits the context with the answer
        assert (len(system) + len(user)) / 2.5 + ask_mod.ANSWER_TOKENS <= num_ctx * 1.1
        assert "Material:\n## " in user and out["meetings_read"] >= 1


def test_a_context_overflow_is_retried_with_half_the_room(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    svc = _svc(manager, tmp_path)
    for i in range(3):
        _meeting(svc, f"Planning {i}", _hour("pricing"), day=f"2026-11-{10 + i:02d}")
    llm = Recorder(fail_first="local AI HTTP 400 the prompt is longer than the context length currently available "
                              "to the model")
    out = ask_mod.ask(svc.repo, llm, "What about pricing and the budget?", today=TODAY)
    first, second = (len(u) for _, u in llm.calls)
    assert second < first and out["prompt_tokens"] <= ask_mod.prompt_budget(ask_mod.ASK_CTX // 2)
    # any other local AI failure is not retried
    with pytest.raises(LocalAIError):
        ask_mod.ask(svc.repo, Recorder(fail_first="local AI unreachable"), "pricing", today=TODAY)


def test_kimi_reads_the_relevant_meetings_whole(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    svc = _svc(manager, tmp_path)
    long = _meeting(svc, "Pricing review", _hour("pricing", 400))
    _meeting(svc, "Garden club", [("Bo", "The tomatoes need more sun this year.")] * 3)
    llm = Recorder("Higher tiers [Pricing review @ 00:10].")
    out = ask_mod.ask_full(svc.repo, llm, "What about pricing?", today=TODAY)
    user = llm.calls[-1][1]
    assert "Turn 0:" in user and "Turn 399:" in user and "tomatoes" not in user  # the whole transcript, only it
    assert out["sources"][0]["meeting_id"] == long and out["sources"][0]["at"] == "00:10"


def test_meeting_chats_keep_their_sources() -> None:
    from service.storage.db import Database
    db = Database(":memory:")
    events: list[str] = []
    store = ChatStore(db, lambda kind, data: events.append(kind))
    cid = store.append(None, [{"who": "you", "text": "Who sends the budget?"},
                              {"who": "pip", "text": "Sam [Budget chat @ 00:05].", "engine": "local/x",
                               "sources": [{"meeting_id": "meet_1", "title": "Budget chat", "start_s": 5, "at": "00:05",
                                            "junk": "x" * 999}, {"no": "id"}]}],
                       title="Who sends the budget?", kind="meeting")
    chat = store.get(cid)
    assert chat is not None and chat["kind"] == "meeting" and events == ["chats_updated"]
    assert chat["lines"][1]["sources"] == [{"meeting_id": "meet_1", "title": "Budget chat", "date": "", "kind": "",
                                            "start_s": 5.0, "at": "00:05"}]
    assert store.list()[0]["kind"] == "meeting"


def test_asking_over_http_saves_the_chat_and_follow_ups_continue_it(tmp_path) -> None:  # type: ignore[no-untyped-def]
    ollama = FakeOllama()
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"),
                 pip_local_ai_url=ollama.url)
    with TestClient(create_app(s)) as c:
        svcs = c.app.state.services  # type: ignore[attr-defined]
        mid = _meeting(svcs.meetings, "Budget chat", [("Ana", "Hello."), ("Sam", "I'll send the Q3 budget."),
                                                      ("Ana", "Thanks.")])
        first = c.post("/api/v1/meetings/ask", json={"question": "Who sends the Q3 budget?", "save": True}).json()
        cid = first["chat_id"]
        req = ollama.chats[-1]
        assert req["options"]["num_ctx"] == ask_mod.ASK_CTX  # one size for every question
        listed = c.get("/api/v1/chats").json()["chats"]
        assert listed[0]["id"] == cid and listed[0]["kind"] == "meeting" and listed[0]["title"] == "Who sends the Q3 budget?"
        follow = c.post("/api/v1/meetings/ask", json={"question": "And by when?", "chat_id": cid}).json()
        assert follow["chat_id"] == cid
        assert "Q: Who sends the Q3 budget?" in ollama.chats[-1]["messages"][-1]["content"]  # history from the chat
        chat = c.get(f"/api/v1/chats/{cid}").json()
        assert [ln["who"] for ln in chat["lines"]] == ["you", "pip", "you", "pip"]
        assert chat["lines"][1]["sources"][0]["meeting_id"] == mid and chat["lines"][1]["engine"] == "local/gemma4:e4b"
        # without save nothing is kept (connected apps, MCP)
        n = len(c.get("/api/v1/chats").json()["chats"])
        assert "chat_id" not in c.post("/api/v1/meetings/ask", json={"question": "Who sends the budget?"}).json()
        assert len(c.get("/api/v1/chats").json()["chats"]) == n
    ollama.close()
