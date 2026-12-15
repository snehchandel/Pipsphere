"""Ask AI beyond exact words, and meetings that link up (ADR-064): alias groups, the newest-notes fallback, search
by meaning fused with FTS5 by rank, series and topic neighbours, replaced decisions, scope, the change log in
summaries, and the topic / series hubs in the Obsidian vault. Every person, task and term here is fictional."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

from service.meetings import ask as ask_mod
from service.meetings import links as links_mod
from service.meetings.aliases import Aliases, parse
from service.meetings.local_ai import LocalAI
from service.meetings.obsidian import MARK, ObsidianVault
from service.meetings.service import MeetingService
from service.meetings.vectors import VectorIndex, passages

from tests.support.fake_ollama import FakeOllama
from tests.support.meeting_audio import ScriptedSegmentsSTT

TODAY = date(2026, 11, 26)


class Recorder:  # test double for the model call
    def __init__(self, answer: str = "It moved [Weekly sync 2 @ 00:00].") -> None:
        self.calls: list[tuple[str, str]] = []
        self.answer = answer

    def __call__(self, system: str, user: str) -> str:
        self.calls.append((system, user))
        return self.answer


def _svc(manager, tmp_path: Path, **kw: Any) -> MeetingService:  # type: ignore[no-untyped-def]
    return MeetingService(manager, tmp_path, "small.en", lambda k, p: None, local_ai=kw.pop("local_ai", None),
                          stt=ScriptedSegmentsSTT([(0.0, 0.9, "Hello there.")]), **kw)  # type: ignore[arg-type]


def _meeting(svc: MeetingService, title: str, lines: list[tuple[str, str]], day: str = "2026-11-24",
             summary: dict[str, Any] | None = None) -> str:
    mid = svc.repo.create(title, f"{day}T15:00:00Z", "America/Toronto", "", status="READY")
    names = list(dict.fromkeys(n for n, _ in lines))
    segs = [{"start_s": i * 5.0, "end_s": i * 5.0 + 4.5, "text": t, "speaker_key": f"S{names.index(n) + 1}"}
            for i, (n, t) in enumerate(lines)]
    svc.repo.replace_transcript(mid, segs, [{"key": f"S{i + 1}", "name": n} for i, n in enumerate(names)])
    svc.repo.update(mid, duration_s=len(lines) * 5.0, **({"summary_json": json.dumps(summary)} if summary else {}))
    svc.touched(mid)
    return mid


def _sum(text: str, decisions: list[str], topics: list[str], **kw: Any) -> dict[str, Any]:
    return {"title": "x", "summary": text, "decisions": decisions, "action_items": kw.pop("actions", []),
            "topics": topics, "key_points": [], "outcome": text, **kw}


# ---- aliases ----------------------------------------------------------------------------------------------------
def test_alias_groups_search_every_form_but_never_everyday_words() -> None:
    al = Aliases()
    groups = ask_mod.term_groups("Which DE got a new field?", al)
    assert any("data extension" in g and "de" in g for g in groups) and ["field"] in groups
    fts = ask_mod.fts_query("Which DE got a new field?", aliases=al)
    assert fts.startswith("(") and '"data extension" OR' in fts and fts.endswith(' AND "new" AND "field"')
    # "as" is a word: only "AS" in capitals means Automation Studio, and "as" itself is never searched for
    assert not any("automation studio" in g for g in ask_mod.term_groups("as soon as possible", al))
    auto = next(g for g in ask_mod.term_groups("Did the AS job run?", al) if "automation studio" in g)
    assert "as" not in auto
    # a phrase is one term; the embedding text gets the full name next to the short one, once
    assert ask_mod.term_groups("click-through rate dropped", al)[0][0] == "click through rate"
    assert al.annotate("The DE and the DE again") == "The DE (Data Extension) and the DE again"
    # the user's own groups come first; a line with one form is ignored
    mine = Aliases.with_user(["PO = purchase order", "lonely"], builtin=False)
    assert parse(["PO = purchase order", "lonely"]) == [("PO", "purchase order")] and len(mine.groups) == 1
    assert ask_mod.term_groups("any purchase order news", mine)[0] == ["purchase order", "po"]


def test_a_question_in_short_form_finds_talk_in_long_form(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    svc = _svc(manager, tmp_path)
    mid = _meeting(svc, "Ops call", [("Ana", "We added a Region field to the data extension for leads."), ("Bo", "Good.")])
    q = "Anything about the DE?"  # its only content word is the short form
    assert [m["id"] for m in ask_mod.retrieve(svc.repo, q, today=TODAY).meetings] == [mid]
    # without the alias group the words don't meet (and there are no notes to fall back on)
    assert ask_mod.retrieve(svc.repo, q, today=TODAY, aliases=Aliases([])).meetings == []


# ---- nothing matched: the newest notes, never a dead end ------------------------------------------------------
def test_no_matching_word_reads_the_newest_meetings_notes(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    svc = _svc(manager, tmp_path)
    ids = [_meeting(svc, f"Sync {i}", [("Ana", f"Talk {i}.")], day=f"2026-11-{10 + i}",
                    summary=_sum(f"Meeting {i} went fine.", [], [])) for i in range(7)]
    r = ask_mod.retrieve(svc.repo, "Any zebra migration news?", today=TODAY)
    assert r.fallback and [m["id"] for m in r.meetings] == ids[::-1][:ask_mod.RECENT_FALLBACK]
    llm = Recorder("Nothing about zebras in your recent meetings.")
    out = ask_mod.ask(svc.repo, llm, "Any zebra migration news?", today=TODAY)
    assert out["fallback"] and ask_mod.FALLBACK_NOTE in llm.calls[0][1] and "Meeting 6 went fine." in llm.calls[0][1]


# ---- search by meaning -----------------------------------------------------------------------------------------
def test_search_by_meaning_finds_other_words_and_fuses_by_rank(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    ollama = FakeOllama(models=["gemma4:e4b", "nomic-embed-text"])
    try:
        ai = LocalAI(ollama.url)
        svc = _svc(manager, tmp_path, local_ai=ai)
        vi = VectorIndex(svc.repo.db, ai)
        budget = _meeting(svc, "Planning", [("Ana", "Hello."), ("Sam", "The budget for the launch is too high."),
                                            ("Ana", "Let's cut the print run.")] + [("Bo", "Weather chat.")] * 30)
        _meeting(svc, "Garden club", [("Bo", "The tomatoes need more sun.")] * 3)
        for m in svc.repo.with_status("READY"):
            assert vi.index(svc.repo.get(m["id"]), svc.repo.segments(m["id"]), lambda: False)
        assert vi.status()["meetings"] == 2 and vi.ready()
        n = ollama.embeds
        assert vi.index(svc.repo.get(budget), svc.repo.segments(budget), lambda: False) and ollama.embeds == n  # unchanged
        q = "What did we say about spend?"
        assert ask_mod.retrieve(svc.repo, q, today=TODAY).meetings == []  # words alone: nothing
        r = ask_mod.retrieve(svc.repo, q, today=TODAY, vectors=lambda t: vi.search(t, min_score=0.2))  # fake scale
        assert [m["id"] for m in r.meetings] == [budget] and r.found and not r.fallback
        assert "budget for the launch" in r.windows[budget][0]["text"]
        # a stopped worker writes nothing and is asked again later
        svc.repo.update(budget, summary_json=json.dumps(_sum("Launch costs.", ["Cut the print run"], ["Launch"])))
        assert not vi.index(svc.repo.get(budget), svc.repo.segments(budget), lambda: True)  # new notes, worker stopped
        assert ask_mod._rrf(["a", "b"], ["b", "c"])["b"] > ask_mod._rrf(["a", "b"], ["b", "c"])["a"]
        # passages: turns grouped to about PASSAGE_CHARS, plus the notes when there are some
        assert {k for k, _, _ in passages(svc.repo.get(budget), svc.repo.segments(budget))} == {"turn", "summary"}
    finally:
        ollama.close()


def test_the_worker_indexes_meetings_when_idle(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    ollama = FakeOllama(models=["gemma4:e4b", "nomic-embed-text"])
    try:
        ai = LocalAI(ollama.url)
        vi = VectorIndex(manager.db, ai)
        svc = _svc(manager, tmp_path, local_ai=ai, vectors=vi)
        _meeting(svc, "Planning", [("Sam", "The budget for the launch is too high.")])
        assert svc.wait_idle(10) and vi.status()["meetings"] == 1
        out = svc.ask("What did we say about spend?", meeting_id=None)  # local AI answers from the fake
        assert out["sources"] and out["engine"] == "local/gemma4:e4b"
    finally:
        ollama.close()


# ---- links: series, neighbours, replaced items, scope -------------------------------------------------------------
def _series(svc: MeetingService) -> tuple[str, str, str]:
    old = _meeting(svc, "Weekly sync 1", [("Ana", "We send the newsletter on Tuesdays.")], day="2026-11-18",
                   summary=_sum("Newsletter timing.", ["Send the newsletter on Tuesdays"], ["Newsletter"],
                                actions=[{"task": "Draft the newsletter", "owner": "Ana", "due": None, "said_at": None}]))
    new = _meeting(svc, "Weekly sync 2", [("Ana", "Open rates were low, so we move it.")], day="2026-11-25",
                   summary=_sum("Moved the send.", ["Move the newsletter send to Thursdays"], ["Newsletter"],
                                changes=[{"area": "schedule", "change": "Newsletter send moved to Thursday 9:00",
                                          "said_at": "00:00"}]))
    garden = _meeting(svc, "Garden club", [("Bo", "The tomatoes need more sun.")], day="2026-11-20")
    return old, new, garden


def test_series_neighbours_replaced_decisions_and_scope(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    svc = _svc(manager, tmp_path)
    old, new, garden = _series(svc)
    lk = svc.links()
    assert links_mod.series_key("Weekly sync #12 (Nov 25)") == "weekly sync" and not links_mod.series_key("Meeting · 10:00")
    assert lk.series[old] == lk.series[new] == "Weekly sync" and garden not in lk.series
    later = lk.superseded_by(old, "Send the newsletter on Tuesdays")
    assert later and later["meeting_id"] == new and lk.superseded_by(new, "Move the newsletter send to Thursdays") is None
    # a question that only reaches the old meeting also reads its series neighbour, and sees the decision was replaced
    r = ask_mod.retrieve(svc.repo, "Anything on Tuesdays?", today=TODAY, links=lk)
    assert [m["id"] for m in r.meetings] == [old, new] and r.related == {new}
    user, _, _ = ask_mod.build_prompt(r, "Which day?", None)
    assert "(replaced later: 2026-11-25 \"Weekly sync 2\"" in user and "schedule: Newsletter send moved" in user
    assert "most recent one is" in ask_mod.ASK_PROMPT
    # scope: a series, a topic, a person (as picked in the graph)
    assert svc.scope_ids(series="Weekly sync") == {old, new} == svc.scope_ids(topic="newsletter")
    assert svc.scope_ids(person="Bo") == {garden} and svc.scope_ids() is None
    assert ask_mod.retrieve(svc.repo, "newsletter", today=TODAY, scope={garden}).meetings == []
    # the next summary of the series gets the previous one as background
    ctx = svc._context(svc.repo.get(new) or {})
    assert "Previous meeting in this series \"Weekly sync\"" in ctx and "Send the newsletter on Tuesdays" in ctx


def test_vault_gets_frontmatter_changes_and_newest_first_hubs(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()
    svc = _svc(manager, tmp_path, vault=lambda: ObsidianVault(vault_dir), vocabulary=lambda: ["Tomato Plan"])
    old, new, _ = _series(svc)
    assert svc.sync_vault_all() == 3
    note = (vault_dir / (svc.repo.get(new) or {})["vault_note"]).read_text(encoding="utf-8")
    assert 'series: "[[Weekly sync (series)]]"' in note and "status: done" in note and "changes: 1" in note
    assert "## Data, tracking and report changes" in note and "**schedule**: Newsletter send moved to Thursday 9:00" in note
    old_note = (vault_dir / (svc.repo.get(old) or {})["vault_note"]).read_text(encoding="utf-8")
    assert "status: open" in old_note and "→ replaced 2026-11-25 in [[" in old_note
    hub = (vault_dir / "PIP Meetings/Topics/Newsletter.md").read_text(encoding="utf-8")
    current, rest = hub.split("## Replaced by a later meeting")
    assert "Move the newsletter send to Thursdays" in current and "Tuesdays" not in current
    assert "~~Send the newsletter on Tuesdays~~" in rest and "#superseded" in rest and "- [ ] Draft the newsletter" in rest
    assert hub.index("Weekly sync 2") < hub.rindex("Weekly sync 1")  # meetings newest first
    series_hub = vault_dir / "PIP Meetings/Series/Weekly sync (series).md"
    assert "type: pip-series" in series_hub.read_text(encoding="utf-8")
    # the user's text under the marker survives a rewrite
    series_hub.write_text(series_hub.read_text(encoding="utf-8").replace(MARK, MARK + "\nMy own line"), encoding="utf-8")
    svc.sync_vault_all()
    assert "My own line" in series_hub.read_text(encoding="utf-8")


# ---- the change log in summaries ---------------------------------------------------------------------------------
def test_careful_summary_logs_checked_changes(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    ollama = FakeOllama()
    try:
        svc = _svc(manager, tmp_path, local_ai=LocalAI(ollama.url))
        mid = _meeting(svc, "Data review", [("Sam", "Morning."), ("Ana", "I added a Region field to the Leads data extension."),
                                            ("Sam", "Great, thanks.")])
        svc.enqueue_summary(mid)
        assert svc.wait_idle(30)
        sm = (svc.repo.get(mid) or {})["summary"]
        assert sm["changes"] == [{"area": "data", "change": "Add a Region field to the Leads data extension",
                                  "said_at": "00:05"}]
        assert any("Candidate" in c["messages"][-1]["content"] and "(change)" in c["messages"][-1]["content"]
                   for c in ollama.chats)  # checked against its excerpt like decisions and action items
        hits = ask_mod.search(svc.repo, "Region field")
        assert any(h["kind"] == "change" for h in hits)  # and searchable
    finally:
        ollama.close()
