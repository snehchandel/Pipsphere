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

    def __call__(self, system: str, user: str, max_out: int = 0) -> str:
        self.calls.append((system, user))
        if self.fail_first and len(self.calls) == 1:
            raise LocalAIError(self.fail_first)
        return self.answer


class Reader(Recorder):  # reads one meeting at a time: `notes` = {text in the meeting's part: the reader's reply}
    def __init__(self, notes: dict[str, str], *answers: str) -> None:
        super().__init__()
        self.notes, self.answers = notes, list(answers)

    def __call__(self, system: str, user: str, max_out: int = 0) -> str:
        self.calls.append((system, user))
        if system == ask_mod.READ_PROMPT:
            return next((v for k, v in self.notes.items() if k in user), "none")
        return self.answers.pop(0)

    def final(self) -> list[str]:
        return [u for s, u in self.calls if s == ask_mod.FACTS_PROMPT]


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
        for system, user in llm.calls:  # reading one meeting at a time stays far below the full context
            assert system != ask_mod.READ_PROMPT or len(system) + len(user) < 3 * ask_mod.prompt_budget(16384)


def test_a_context_overflow_is_retried_with_half_the_room(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    svc = _svc(manager, tmp_path)
    for i in range(3):
        _meeting(svc, f"Planning {i}", _hour("pricing"), day=f"2026-11-{10 + i:02d}")
    llm = Recorder(fail_first="local AI HTTP 400 the prompt is longer than the context length currently available "
                              "to the model")
    out = ask_mod.ask(svc.repo, llm, "What about pricing and the budget?", today=TODAY)
    assert [s == ask_mod.READ_PROMPT for s, _ in llm.calls] == [True, False]  # then the single pass in half the room
    assert out["prompt_tokens"] <= ask_mod.prompt_budget(ask_mod.ASK_CTX // 2)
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


# ---- which meeting, whose words, misspellings: settled before any search (ADR-066) ------------------------------
def _long(before: int, word: str) -> str:
    """One long turn whose telling word comes after `before` characters of other talk."""
    filler = "we went over the weekly numbers and the plan for the quarter again "
    return (filler * (before // len(filler) + 1))[:before] + f" I spent two years in {word} on a contract back then."


def test_last_meeting_pins_the_newest_and_reads_the_named_speakers_own_lines(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    svc = _svc(manager, tmp_path)
    # older meeting whose title holds the name and whose text mentions the place: the old routing picked this one
    old = _meeting(svc, "Dana weekly handover", [("Lee", "Dana covered Vermont last year."), ("Dana", "Right.")],
                   day="2026-11-20")
    other = _meeting(svc, "Budget review", [("Ana", "Nothing about the trip.")], day="2026-11-25")
    new = _meeting(svc, "Dana - Lee 1 on 1", [("Lee", "How was your week?"), ("Dana", _long(900, "Vermont")),
                                              ("Lee", "Interesting.")], day="2026-11-25")
    svc.repo.update(new, started_at="2026-11-25T18:00:00Z")  # the newest of the two that day
    q = "what was dana mentioning about vermnot in the last meeting"  # misspelled, as typed
    r = ask_mod.retrieve(svc.repo, q, today=TODAY)
    assert r.focus == [new] and [m["id"] for m in r.meetings] == [new] and r.people == ["Dana"]
    user, read, _ = ask_mod.build_prompt(r, q, None)
    # the long turn is cut around the word, not after its first 700 characters
    assert "two years in Vermont" in user and "Dana covered" not in user
    assert '(The question is about the most recent meeting with Dana: "Dana - Lee 1 on 1" recorded 2026-11-25.' in user
    assert {s["meeting_id"] for s in read} == {new} and old and other
    # one meeting read: a bare "[00:05]" (a small model leaving the title out) still becomes its source button
    cited = ask_mod.cited_sources(svc.repo, "She was in Vermont [00:05].", read)
    assert [(c["meeting_id"], c["at"]) for c in cited] == [(new, "00:05")]
    # "the last meeting" with no name: the newest meeting at all; a follow-up keeps the pin
    r2 = ask_mod.retrieve(svc.repo, "what happened in the last meeting?", today=TODAY)
    assert r2.focus == [new]
    r3 = ask_mod.retrieve(svc.repo, "and what did she say after that?", today=TODAY,
                          history=[{"question": q, "answer": "Vermont [Dana - Lee 1 on 1 @ 00:05]."}])
    assert r3.focus == [new] and r3.people == ["Dana"]
    # "the last 2 meetings", and a qualifier that names a title
    assert ask_mod.retrieve(svc.repo, "the last 2 meetings", today=TODAY).focus == [new, other]
    assert ask_mod.retrieve(svc.repo, "in the last handover meeting?", today=TODAY).focus == [old]


def test_a_video_label_and_filler_words_do_not_hide_the_project(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    """A clip labelled "Orbit video" made "Orbit" a speaker's name, so the project was cut out of the search."""
    svc = _svc(manager, tmp_path)
    orbit = _meeting(svc, "Project Orbit regroup", [("Sam", "I will draft the Orbit emails."), ("Orbit video", "Intro.")],
                     day="2026-11-17")
    for i in range(6):
        _meeting(svc, f"Garden review {i}", [("Sam", "Review the core items, I need to work on my part of the list.")],
                 day=f"2026-11-{18 + i}")
    q = "Review what are the core items that Sam needs to work on as part of project Orbit"
    r = ask_mod.retrieve(svc.repo, q, today=TODAY)
    assert r.people == ["Sam"] and r.outcome
    assert r.meetings[0]["id"] == orbit
    assert "orbit" in r.subject and "(The question is about: " in ask_mod.build_prompt(r, q, None)[0]
    # the label's full name still names it, and a question of only filler words still searches for them
    assert ask_mod.people_asked("what did the Orbit video say", svc.repo.list()) == ["Orbit video"]
    assert ask_mod.words("the core items") == ["core", "items"]


def test_a_title_or_a_written_date_names_the_meeting(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    svc = _svc(manager, tmp_path)
    a1 = _meeting(svc, "Orbit Weekly Sync", [("Ana", "The launch moved."), ("Orbit video", "Intro clip.")],
                  day="2026-11-17")
    a2 = _meeting(svc, "Orbit Weekly Sync", [("Ana", "Launch is on track."), ("Sam", "Good.")], day="2026-11-24")
    web = _meeting(svc, "Orbit Webinar", [("Ana", "Launch questions from the audience.")], day="2026-11-25")
    q = "what did Ana say about the launch in the orbit weekly sync"
    r = ask_mod.retrieve(svc.repo, q, today=TODAY)
    assert sorted(r.titled) == sorted([a1, a2]) and {m["id"] for m in r.meetings} == {a1, a2} and web
    assert r.people == ["Ana"]  # "Orbit video" is not a person here: "orbit" names the title
    user, _, _ = ask_mod.build_prompt(r, q, None)
    assert "(The question names these meetings:" in user
    # with "last": the newest of the series
    assert ask_mod.retrieve(svc.repo, "the last orbit weekly sync", today=TODAY).focus == [a2]
    # a written date names the day's meetings
    r = ask_mod.retrieve(svc.repo, "what was said about the launch on nov 17th?", today=TODAY)
    assert [m["id"] for m in r.meetings] == [a1] and r.span == (date(2026, 11, 17), date(2026, 11, 17))
    assert "(The question is about meetings recorded on 2026-11-17.)" in ask_mod.build_prompt(r, "x", None)[0]


@pytest.mark.parametrize(("text", "day"), [
    ("the meeting on 2026-11-03", date(2026, 11, 3)), ("the 11/3 call", date(2026, 11, 3)),
    ("nov 3rd", date(2026, 11, 3)), ("November 3, 2025", date(2025, 11, 3)), ("3rd of november", date(2026, 11, 3)),
    ("sept 9th", date(2026, 9, 9)), ("dec 1st", date(2025, 12, 1)),  # no year and later than today: last year
    ("maybe 2 people", None), ("marco 10 said", None),
])
def test_written_dates(text: str, day: date | None) -> None:
    assert ask_mod.dates_asked(text, TODAY) == ((day, day) if day else None)


def test_recent_phrases() -> None:
    f = ask_mod.focus_asked("what did we agree in my latest 1:1?")
    assert f is not None and f.count == 1
    f = ask_mod.focus_asked("summarise the last three meetings")
    assert f is not None and f.count == 3
    f = ask_mod.focus_asked("the previous call about pricing")
    assert f is not None and f.qualifiers == ["pricing"]
    assert ask_mod.focus_asked("what did we decide last week?") is None
    assert ask_mod.focus_asked("summarise last week's meetings") is None  # a date range, not "the last meetings"


def test_spelling_fixes_only_unknown_words_to_a_near_indexed_one(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    svc = _svc(manager, tmp_path)
    _meeting(svc, "Travel", [("Ana", "The Vermont office opens in spring."), ("Sam", "And the budgets?")])
    fix = lambda w: ask_mod.spelling_fix(svc.repo, w)
    assert fix("vermnot") == "vermont" and fix("vermontts") == "vermont"
    assert fix("budgets") is None   # known (stemmed like the index)
    assert fix("zebra") is None     # nothing near
    assert fix("sprin") == "spring"  # one letter missing
    assert fix("spng") is None      # under 5 letters: too easy to turn into another word


def test_long_turns_are_cut_around_the_question_words() -> None:
    text = "x " * 600 + "the Vermont office " + "y " * 600
    cut = ask_mod._cut(text, ["vermo"])
    assert "Vermont" in cut and len(cut) <= ask_mod.TURN_CHARS + 6 and cut.startswith("… ")
    assert ask_mod._cut("short turn", ["vermo"]) == "short turn"
    assert ask_mod._cut(text, ["absent"]).endswith(" …")


# ---- @mentions picked from the Ask box's list (ADR-067) ----------------------------------------------------------
def test_mentions_pick_people_and_meetings_exactly(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    svc = _svc(manager, tmp_path)
    s1 = _meeting(svc, "Orbit Weekly Sync", [("Ana", "Launch slipped a week."), ("Sam Lee", "Budget is fine.")],
                  day="2026-11-17")
    s2 = _meeting(svc, "Orbit Weekly Sync", [("Ana", "Launch is on track."), ("Bo", "The budget grew.")],
                  day="2026-11-24")
    other = _meeting(svc, "Garden club", [("Sam Lee", "The budget for seeds."), ("Bo", "Tomatoes.")], day="2026-11-25")
    # one dated meeting: only it, whatever the other words say
    q = "what did @Ana say about the launch in @Orbit Weekly Sync (2026-11-17)?"
    r = ask_mod.retrieve(svc.repo, q, today=TODAY)
    assert [m["id"] for m in r.meetings] == [s1] and r.titled == [s1] and r.people == ["Ana"]
    user, _, _ = ask_mod.build_prompt(r, q, None)
    assert '(The question names this meeting: "Orbit Weekly Sync" recorded 2026-11-17.' in user
    # a title alone: the whole series; case does not matter
    r = ask_mod.retrieve(svc.repo, "budget in @orbit weekly sync", today=TODAY)
    assert sorted(r.titled) == sorted([s1, s2]) and other not in {m["id"] for m in r.meetings}
    # a person with a two-word name: only the meetings they spoke in
    r = ask_mod.retrieve(svc.repo, "what did @Sam Lee say about the budget?", today=TODAY)
    assert {m["id"] for m in r.meetings} <= {s1, other} and r.people == ["Sam Lee"] and s2
    # a follow-up without a mention keeps the one before
    r = ask_mod.retrieve(svc.repo, "and what else?", today=TODAY,
                         history=[{"question": q, "answer": "It slipped [Orbit Weekly Sync @ 00:00]."}])
    assert [m["id"] for m in r.meetings] == [s1] and r.people == ["Ana"]
    # an "@" before nothing known (an e-mail address, a half-typed name) is just text
    people, meetings, spans = ask_mod.mentions_in("mail @nobody or ana@example.com and @Anabel", svc.repo.list())
    assert people == [] and meetings == [] and spans == []


def test_the_mention_list_over_http(tmp_path) -> None:  # type: ignore[no-untyped-def]
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"))
    with TestClient(create_app(s)) as c:
        svcs = c.app.state.services  # type: ignore[attr-defined]
        a = _meeting(svcs.meetings, "Orbit Weekly Sync", [("Ana", "Hi."), ("Speaker 2", "Hello.")], day="2026-11-17")
        _meeting(svcs.meetings, "Orbit Weekly Sync", [("Ana", "Hi."), ("Bo", "Yes.")], day="2026-11-24")
        gone = _meeting(svcs.meetings, "Old plans", [("Cy", "Bye.")], day="2026-11-10")
        svcs.meetings.repo.update(gone, archived=1)
        out = c.get("/api/v1/meetings/mentions").json()
        assert out["people"] == [{"name": "Ana", "meetings": 2}, {"name": "Bo", "meetings": 1}]  # no Speaker 2, no Cy
        assert [m["label"] for m in out["meetings"]] == ["Orbit Weekly Sync (2026-11-24)", "Orbit Weekly Sync (2026-11-17)"]
        assert out["meetings"][1]["id"] == a
        assert out["series"] == [{"title": "Orbit Weekly Sync", "meetings": 2, "last": "2026-11-24"}]


# ---- misspelled names and titles, and the corrections shown under the answer (ADR-068) ---------------------------
def test_misspelled_names_and_titles_are_read_and_reported(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    svc = _svc(manager, tmp_path)
    sync = _meeting(svc, "Orbit Planning Sync", [("Lorna Diaz", "The launch moved to March."), ("Bo", "Okay.")],
                    day="2026-11-20")
    talk = _meeting(svc, "Garden club", [("Steven", "Bo said the Vermont trip is on."), ("Bo", "Yes.")],
                    day="2026-11-24")
    q = "what did lonra say about the launch in the orbit planing sync?"
    r = ask_mod.retrieve(svc.repo, q, today=TODAY)
    assert [m["id"] for m in r.meetings] == [sync] and r.people == ["Lorna Diaz"]
    assert {"typed": "lonra", "used": "Lorna", "kind": "person"} in r.corrections
    assert {"typed": "planing", "used": "planning", "kind": "meeting"} in r.corrections
    r = ask_mod.retrieve(svc.repo, "what did stevn say about the vermnot trip?", today=TODAY)
    assert r.people == ["Steven"] and talk in {m["id"] for m in r.meetings}
    assert [c["typed"] for c in r.corrections] == ["stevn", "vermnot"]
    # correct words, and a word the meetings hold, are never "fixed" into a name
    assert ask_mod.retrieve(svc.repo, "what did Lorna say about the launch?", today=TODAY).corrections == []
    assert ask_mod.people_asked("the launch moved", svc.repo.list(), known=svc.repo.has_term) == []
    # two names equally near: no guess
    pool = [{"speaker_names": ["Dana", "Dina"]}]
    assert ask_mod.people_asked("what did dena say", pool, known=lambda w: False) == []


def test_corrections_are_answered_and_kept_in_the_chat(tmp_path) -> None:  # type: ignore[no-untyped-def]
    ollama = FakeOllama()
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"),
                 pip_local_ai_url=ollama.url)
    with TestClient(create_app(s)) as c:
        svcs = c.app.state.services  # type: ignore[attr-defined]
        _meeting(svcs.meetings, "Trip chat", [("Ana", "The Vermont office opens soon."), ("Sam", "Good.")])
        out = c.post("/api/v1/meetings/ask", json={"question": "what about the vermnot office?", "save": True}).json()
        assert out["corrections"] == [{"typed": "vermnot", "used": "vermont", "kind": "word"}]
        chat = c.get(f"/api/v1/chats/{out['chat_id']}").json()
        assert chat["lines"][1]["corrections"] == out["corrections"]


def test_a_meeting_named_earlier_stays_the_chats_subject(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    """ADR-070: a follow-up with none of the follow-up words ("what were the comments about pricing in detail") once
    searched every meeting and answered from another one that talked about pricing more."""
    svc = _svc(manager, tmp_path)
    review = _meeting(svc, "Orbit Monthly Review", [("Ana", "Pricing for the starter plan went up a little."),
                                                     ("Sam", "Weather.")], day="2026-11-24")
    other = _meeting(svc, "Atlas handover", [("Lee", "Pricing pricing pricing, the pricing reports, pricing.")] * 6,
                     day="2026-11-20")
    hist = [{"question": "were there questions about discounts in the orbit monthly review?", "answer": "No."},
            {"question": "were there any questions about pricing at all", "answer": "Down [Orbit Monthly Review @ 00:00]."}]
    q = "what were the comments about pricing in detail"
    assert not ask_mod.follow_up(q) and not ask_mod.follow_up("were there any notes on pricing")
    r = ask_mod.retrieve(svc.repo, q, hist, today=TODAY)
    assert [m["id"] for m in r.meetings] == [review] and r.carried and r.detail
    user, _, _ = ask_mod.build_prompt(r, q, hist)
    assert '(This conversation is about this meeting: "Orbit Monthly Review"' in user
    assert ask_mod.scope_of(r) == {"meetings": ["Orbit Monthly Review"], "carried": True, "detail": True}
    # widening ends it, now and for the questions after
    r = ask_mod.retrieve(svc.repo, "what about pricing across all meetings", hist, today=TODAY)
    assert other in [m["id"] for m in r.meetings] and not r.carried
    wide = [*hist, {"question": "what about pricing across all meetings", "answer": "..."}]
    assert not ask_mod.retrieve(svc.repo, "and the pricing reports?", wide, today=TODAY).carried
    # naming another meeting moves the chat there
    r = ask_mod.retrieve(svc.repo, "pricing in the atlas handover", hist, today=TODAY)
    assert r.titled == [other] and not r.carried
    # no meeting named in the chat: nothing carried
    assert not ask_mod.retrieve(svc.repo, "pricing", [{"question": "any pricing news?", "answer": "x"}],
                                today=TODAY).carried


def test_detailed_questions_get_wider_passages_a_longer_answer_and_their_own_instructions(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    svc = _svc(manager, tmp_path)
    lines = [("Ana", f"Filler line {i} about the weather and lunch plans today.") for i in range(30)]
    lines[15] = ("Sam", "The pricing report shows prices rose by a fifth last month.")
    mid = _meeting(svc, "Budget chat", lines)
    short = ask_mod.retrieve(svc.repo, "what about the pricing report?", today=TODAY)
    long = ask_mod.retrieve(svc.repo, "explain the pricing report discussion in detail", today=TODAY)
    assert not short.detail and long.detail
    assert len(long.windows[mid][0]["text"]) > len(short.windows[mid][0]["text"])
    assert ask_mod.system_prompt(long) is ask_mod.ASK_PROMPT_DETAIL and "in the order it happened" in ask_mod.ASK_PROMPT_DETAIL
    assert ask_mod.prompt_budget(8192, ask_mod.answer_tokens(long)) < ask_mod.prompt_budget(8192)
    calls: list[dict[str, Any]] = []

    def llm(system: str, user: str, **kw: Any) -> str:
        calls.append({"system": system, **kw})
        return "Sam said prices rose [Budget chat @ 01:15]."
    out = ask_mod.ask(svc.repo, llm, "explain the pricing report discussion in detail", today=TODAY)
    assert calls[0]["max_out"] == ask_mod.ANSWER_TOKENS_DETAIL and calls[0]["system"] == ask_mod.ASK_PROMPT_DETAIL
    assert out["prompt_tokens"] <= ask_mod.prompt_budget(ask_mod.ASK_CTX, ask_mod.ANSWER_TOKENS_DETAIL)
    ask_mod.ask(svc.repo, llm, "what about the pricing report?", today=TODAY)  # short: read the meeting, then answer
    assert calls[1]["system"] == ask_mod.READ_PROMPT and calls[1]["max_out"] == ask_mod.READ_TOKENS
    assert calls[-1]["system"] == ask_mod.ASK_PROMPT and "max_out" not in calls[-1]  # no notes came: the single pass


# ---- reading one meeting at a time, then answering from the notes (ADR-075) ---------------------------------------
def test_each_meeting_is_read_alone_and_the_answer_comes_from_the_notes(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    svc = _svc(manager, tmp_path)
    plan = _meeting(svc, "Bakery plan", [("Ana", "The oven for the bakery costs 900."), ("Sam", "Buy it in May.")])
    tour = _meeting(svc, "Bakery tour", [("Lee", "The bakery has a blue door and an oven.")])
    llm = Reader({"costs 900": "ANSWERS: yes\n- The oven costs 900 [00:00]\n- Sam: buy it in May. [Bakery plan @ 00:05]",
                  "blue door": "ANSWERS: no\n- The bakery has a blue door [00:00]\n- The transcript does not mention a price [00:00]\n- none"},
                 "It costs 900 [Bakery plan @ 00:00].")
    out = ask_mod.ask(svc.repo, llm, "What does the bakery oven cost?", today=TODAY)
    reads = [u for s, u in llm.calls if s == ask_mod.READ_PROMPT]
    assert len(reads) == 2 and not any("costs 900" in u and "blue door" in u for u in reads)
    final, = llm.final()
    assert "- The oven costs 900 [Bakery plan @ 00:00]" in final and "- Sam: buy it in May. [Bakery plan @ 00:05]" in final
    assert "does not mention" not in final
    assert final.index("costs 900") < final.index("blue door")  # the meeting that answers comes first
    assert out["answer"].startswith("It costs 900") and [s["meeting_id"] for s in out["sources"]] == [plan] and tour


def test_not_covered_is_asked_again_when_a_reader_found_the_answer(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    svc = _svc(manager, tmp_path)
    _meeting(svc, "Bakery plan", [("Ana", "The oven for the bakery costs 900.")])
    yes = {"costs 900": "ANSWERS: yes\n- The oven costs 900 [00:00]"}
    llm = Reader(yes, "The meetings do not cover that.", "900 [Bakery plan @ 00:00].")
    assert ask_mod.ask(svc.repo, llm, "What will the bakery oven cost?", today=TODAY)["answer"].startswith("900")
    llm = Reader({"costs 900": "ANSWERS: no\n- The oven costs 900 [00:00]"}, "The meetings do not cover that.")
    assert "not cover" in ask_mod.ask(svc.repo, llm, "Who cleans the bakery oven?", today=TODAY)["answer"]  # asked once


def test_the_closest_meeting_is_read_whole_in_parts(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    svc = _svc(manager, tmp_path)
    lines = [("Ana", f"Line {i} about the garden fence, its paint and the long list of plants.") for i in range(400)]
    mid = _meeting(svc, "Garden plan", lines)
    r = ask_mod.retrieve(svc.repo, "garden plan fence", today=TODAY)
    m = next(m for m in r.meetings if m["id"] == mid)
    parts = ask_mod.read_material(svc.repo, r, m, whole=True)
    assert 1 < len(parts) <= ask_mod.READ_PARTS and all(len(p) < ask_mod.READ_CHARS * 1.2 for p in parts)
    assert all(any(f"Line {i} " in p for p in parts) for i in range(400))  # nothing skipped
    assert len(ask_mod.read_material(svc.repo, r, m)) == 1  # not whole: its closest passages


def test_my_one_on_ones_are_all_read_in_date_order(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    svc = _svc(manager, tmp_path)
    ids = [_meeting(svc, t, [("Ana", "The kiln is booked.")], day=d) for t, d in
           (("Ana 1 on 1", "2026-11-10"), ("Ana 1:1", "2026-11-17"), ("Kiln club", "2026-11-18"))]
    r = ask_mod.retrieve(svc.repo, "what came up in my 1 on 1s?", today=TODAY, links=svc.links(), me="Sam")
    assert {m["id"] for m in r.meetings} == set(ids[:2])
    assert ask_mod.one_on_one("my 1:1 with Ana") == ask_mod.one_on_one("my 1 on 1 with Ana")


def test_same_fact_needs_the_same_numbers() -> None:
    assert ask_mod._same_fact("The oven costs 900 in May", "In May the oven costs 900")
    assert not ask_mod._same_fact("The oven costs 900 in May", "The oven costs 950 in May")
