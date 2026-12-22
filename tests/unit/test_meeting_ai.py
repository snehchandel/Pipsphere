"""Meeting summaries on this PC (local AI, part by part), how they share the machine with transcriptions and voice
commands, the Obsidian vault, and search / questions across meetings."""
from __future__ import annotations

import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from fastapi.testclient import TestClient
from service.config import Settings
from service.main import create_app
from service.meetings import ask as ask_mod
from service.meetings import summarize as summ
from service.meetings.local_ai import LocalAI
from service.meetings.obsidian import MARK, ObsidianVault, safe_name
from service.meetings.service import MeetingService, wav_header

from tests.support.fake_ollama import SUMMARY, FakeOllama, answer
from tests.support.meeting_audio import ScriptedSegmentsSTT


class ScriptedLLM:  # test double for LocalAI: records calls, answers like a model would
    engine = "local/test"

    def __init__(self, on_call: Any = None) -> None:
        self.calls: list[tuple[str, str]] = []  # (purpose, user text)
        self.ctx: list[int] = []
        self.on_call = on_call
        self.unloads = 0

    def check_ready(self) -> None:
        pass

    def unload(self) -> None:
        self.unloads += 1

    def chat_json(self, system: str, user: str, schema: dict[str, Any], purpose: str, max_out: int = 1200,
                  num_ctx: int = 8192, think: bool = False) -> dict[str, Any]:
        self.calls.append((purpose, user))
        self.ctx.append(num_ctx)
        if self.on_call:
            self.on_call(len(self.calls), purpose)
        out = answer(schema, user)
        assert isinstance(out, dict)
        return out

    def chat_text(self, system: str, user: str, purpose: str, max_out: int = 700, num_ctx: int = 8192,
                  steady: bool = False) -> str:
        self.calls.append((purpose, user))
        return "Sam sends the Q3 budget [Budget chat @ 00:02]."


def _meeting(svc: MeetingService, title: str, lines: list[tuple[str, str]], gap: float = 5.0) -> str:
    """A READY meeting with a transcript: lines = (speaker name, text)."""
    mid = svc.repo.create(title, "2026-11-24T15:00:00Z", "America/Toronto", "", status="READY")
    names = list(dict.fromkeys(n for n, _ in lines))
    segs = [{"start_s": i * gap, "end_s": i * gap + gap - 0.5, "text": t, "speaker_key": f"S{names.index(n) + 1}"}
            for i, (n, t) in enumerate(lines)]
    svc.repo.replace_transcript(mid, segs, [{"key": f"S{i + 1}", "name": n} for i, n in enumerate(names)])
    svc.repo.update(mid, duration_s=len(lines) * gap)
    return mid


def _long(n: int = 260) -> list[tuple[str, str]]:  # ~62k characters: more than one pass holds
    words = "we went through the numbers for the quarter and what each team needs next " * 3
    return [("Ana" if i % 2 else "Sam", f"Point {i}: {words}") for i in range(n)]


def _service(manager, tmp_path: Path, llm: Any = None, **kw: Any) -> MeetingService:  # type: ignore[no-untyped-def]
    return MeetingService(manager, tmp_path, "small.en", lambda k, p: None, local_ai=llm,
                          stt=ScriptedSegmentsSTT([(0.0, 0.9, "Hello there.")]), **kw)  # type: ignore[arg-type]


# ---- summariser -------------------------------------------------------------------------------------------
def test_chunks_follow_turns_and_clean_repairs_model_output() -> None:
    lines = [f"[00:{i:02d}] Ana: " + "x" * 100 for i in range(50)]
    parts = summ.chunks(lines, 1000)
    assert all(len(p) <= 1000 for p in parts) and "\n".join(parts).splitlines() == lines
    out = summ.clean({"title": "", "summary": "  Fine.  ", "decisions": ["Ship it", "ship it", ""],
                      "action_items": [{"task": "Do it", "owner": "null", "due": ""}, {"task": "do it"}, "junk"],
                      "topics": ["#Budget", "budget", "[[Hiring]]"]}, "Weekly")
    assert out["title"] == "Weekly" and out["summary"] == "Fine." and out["decisions"] == ["Ship it"]
    a = out["action_items"]
    assert len(a) == 1 and {k: a[0][k] for k in ("task", "owner", "due", "status")} == \
        {"task": "Do it", "owner": None, "due": None, "status": "new"}
    assert out["topics"] == ["Budget", "Hiring"]
    # placeholders, owners matched to speakers, decisions that only repeat a task, statements posing as tasks
    out = summ.clean({"title": "Sync", "summary": "Short.", "decisions": ["Send the deck to Lee", "Morgan confirms the scope",
                                                                  "No formal decision was made", "Ship on Friday"],
                      "action_items": [{"task": "send the deck to Lee", "owner": "jordan", "due": "Not specified"},
                                       {"task": "The printer issue does not affect customers", "owner": "Lee"},
                                       {"task": "Alex should consider a new tool", "owner": "Alex"},
                                       {"task": "Book the room", "owner": "team", "due": "Friday"},
                                       {"task": "Ask the vendor for a full copy", "owner": "We"}],
                      "key_points": ["00:44 Lee asked", "[01:05] - Jordan agreed", "Sam left"]}, "Sync", ["Jordan"])
    assert [(x["task"], x["owner"], x["due"]) for x in out["action_items"]] == \
        [("Send the deck to Lee", "Jordan", None), ("Book the room", "Everyone", "Friday"),
         ("Ask the vendor for a full copy", "Everyone", None)]
    assert out["decisions"] == ["Ship on Friday"]
    # one time style for key points, whatever the model wrote (gemma4 drops the brackets)
    assert out["key_points"] == ["[00:44] Lee asked", "[01:05] Jordan agreed", "Sam left"]
    assert summ.tidy("um so we we we uh need the, uh, deck") == "so we need the deck"


def test_long_meeting_is_summarised_part_by_part_then_merged(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    llm = ScriptedLLM()
    svc = _service(manager, tmp_path, llm)
    mid = _meeting(svc, "Planning", _long())
    data = summ.summarize(llm, svc.repo.get(mid), svc.repo.segments(mid), careful=False)
    purposes = [p for p, _ in llm.calls]
    assert purposes[:-1] == ["meeting_notes"] * (len(purposes) - 1) and purposes[-1] == "meeting_summary"
    assert len(purposes) >= 3  # >= 2 parts + the merge
    assert all(c <= summ.CTX_MAX for c in llm.ctx)  # every call fits the 16k context on the GPU
    merge = llm.calls[-1][1]
    assert "Part 1/" in merge and len(merge) < 3000  # the merge reads notes, not the transcript
    assert data["title"] == "Budget review" and data["topics"] == ["Q3 budget", "Client deck"]
    # careful (the default): one pass, then the commitments scan, the check against the transcript, the write-up
    short = _meeting(svc, "Quick", [("Ana", "Hi"), ("Sam", "I'll send the Q3 budget.")])
    llm.calls.clear()
    llm.ctx.clear()
    out = summ.summarize(llm, svc.repo.get(short), svc.repo.segments(short))
    assert [p for p, _ in llm.calls] == ["meeting_summary", "meeting_scan", "meeting_verify", "meeting_writeup"]
    assert llm.calls[0][1].split("TASK")[0] == llm.calls[1][1].split("TASK")[0]  # shared prefix: cached by Ollama
    assert "### Section 1" in llm.calls[0][1] and llm.ctx[0] < summ.CTX_MAX  # sized to the prompt
    assert out["outcome"] == "They agreed to present on Friday." and out["action_items"][0]["said_at"] == "00:02"


# ---- sharing the machine ----------------------------------------------------------------------------------
def test_new_transcription_goes_first_and_the_summary_resumes_where_it_stopped(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    order: list[str] = []
    wav = tmp_path / "b.wav"
    pcm = (np.random.default_rng(1).normal(0, 2000, 16000 * 2)).astype("<i2").tobytes()
    wav.write_bytes(wav_header(len(pcm)) + pcm)
    box: dict[str, Any] = {}

    def on_call(n: int, purpose: str) -> None:
        order.append(purpose)
        if n == 1:  # while part 1 of meeting A is being summarised, meeting B arrives for transcription
            box["b"] = svc.import_audio(wav, "Meeting B", datetime(2026, 11, 24, 16, tzinfo=UTC))

    llm = ScriptedLLM(on_call)
    svc = _service(manager, tmp_path, llm, summary_quality=lambda: "fast")
    stt = svc.stt
    orig = stt.transcribe_segments

    def traced(audio: Any, on_segment: Any = None, beam_size: int = 1) -> Any:
        order.append("transcribe")
        return orig(audio, on_segment, beam_size)

    stt.transcribe_segments = traced  # type: ignore[method-assign]
    a = _meeting(svc, "Meeting A", _long())
    svc.enqueue_summary(a)
    assert svc.wait_idle(30)
    parts = sum(1 for p in order if p == "meeting_notes")
    first_t = order.index("transcribe")
    assert order[:first_t] == ["meeting_notes"]  # A stepped aside after its first part...
    assert order[first_t + 1:first_t + parts] == ["meeting_notes"] * (parts - 1)  # ...and resumed without redoing it
    assert order[-1] == "meeting_summary" and order.count("meeting_summary") == 1  # A's merge
    assert svc.repo.get(a)["summary_status"] == "READY"
    assert svc.repo.get(box["b"])["summary_status"] == "NONE"  # transcribed, not summarised: the user asks for that
    assert svc.repo.get(a)["summary_engine"] == "local/test"
    assert llm.unloads >= 1  # the summariser's model was let go before Whisper ran


def test_voice_command_pauses_local_summaries(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    busy = {"on": True}
    llm = ScriptedLLM()
    svc = _service(manager, tmp_path, llm, voice_busy=lambda: busy["on"])
    mid = _meeting(svc, "Standup", [("Ana", "Hi"), ("Sam", "I'll send the Q3 budget.")])
    svc.enqueue_summary(mid)
    time.sleep(0.6)
    assert llm.calls == [] and svc.repo.get(mid)["summary_status"] == "QUEUED"  # PIP is listening: wait
    busy["on"] = False
    assert svc.wait_idle(10) and svc.repo.get(mid)["summary_status"] == "READY"


def test_missing_local_ai_fails_the_summary_without_using_kimi(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    kimi_calls: list[int] = []
    svc = _service(manager, tmp_path, LocalAI("http://127.0.0.1:9"), summarizer=lambda: kimi_calls.append(1))
    mid = _meeting(svc, "Standup", [("Ana", "Hi")])
    svc.enqueue_summary(mid)
    assert svc.wait_idle(10)
    m = svc.repo.get(mid)
    assert m["summary_status"] == "FAILED" and "not running" in m["summary_error"] and kimi_calls == []


# ---- Obsidian ---------------------------------------------------------------------------------------------
def test_obsidian_notes_links_and_the_users_edits_survive(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    root = tmp_path / "vault"
    root.mkdir()
    svc = _service(manager, tmp_path, ScriptedLLM(), vault=lambda: ObsidianVault(root),
                   vocabulary=lambda: ["Kubernetes", "Ana"])
    mid = _meeting(svc, "Meeting · Tue Nov 24, 10:00", [("Ana", "Let's move the cluster to Kubernetes."),
                                                       ("Speaker 02", "I'll send the Q3 budget.")])
    svc._save_summary(mid, summ.clean(dict(SUMMARY), "x"), "local/test")
    m = svc.repo.get(mid)
    assert m["title"] == "Budget review" and m["vault_note"] == "PIP Meetings/2026-11-24 1000 Budget review.md"
    note = (root / m["vault_note"]).read_text(encoding="utf-8")
    assert note.startswith("---\ntype: meeting\n") and '  - "[[Ana]]"' in note and "[[Speaker 02]]" not in note
    assert '"[[Q3 budget]]"' in note and '"[[Kubernetes]]"' in note  # summary topic + the user's own word
    assert "[[2026-11-24]]" in note and "- [ ] Send the Q3 budget — [[Sam]], due Friday" in note
    transcript = root / "PIP Meetings/Transcripts/2026-11-24 1000 Budget review (transcript).md"
    assert "[00:05] **Speaker 02**: I'll send the Q3 budget." in transcript.read_text(encoding="utf-8")
    index = (root / "PIP Meetings/Meetings index.md").read_text(encoding="utf-8")
    assert "[[2026-11-24 1000 Budget review\\|Budget review]]" in index and "| 1 |" in index
    assert (root / "PIP Meetings/_About these notes.md").exists()
    # the user ticks the action item and writes under the marker in Obsidian; then the meeting is renamed in PIP
    path = root / m["vault_note"]
    path.write_text(path.read_text(encoding="utf-8").replace("- [ ] Send", "- [x] Send") + "My own thoughts.\n",
                    encoding="utf-8")
    svc.repo.update(mid, title="Q3 budget review")
    svc.touched(mid)
    m = svc.repo.get(mid)
    new = root / m["vault_note"]
    assert not path.exists() and new.name == "2026-11-24 1000 Q3 budget review.md"
    text = new.read_text(encoding="utf-8")
    assert text.endswith(MARK + "\nMy own thoughts.\n") and "- [x] Send the Q3 budget" in text
    assert m["summary"]["action_items"][0]["done"] is True  # ticked in Obsidian -> done in PIP
    actions = (root / "PIP Meetings/Action items.md").read_text(encoding="utf-8")
    assert actions.index("## Done") < actions.index("Send the Q3 budget")
    assert safe_name('a/b: "c"?') == "a b c"


# ---- search + questions -----------------------------------------------------------------------------------
def test_search_and_questions_use_only_the_matching_passages(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    llm = ScriptedLLM()
    svc = _service(manager, tmp_path, llm)
    budget = _meeting(svc, "Budget chat", [("Ana", "Hello everyone."), ("Sam", "I'll send the Q3 budget by Friday."),
                                           ("Ana", "Great, thanks.")])
    other = _meeting(svc, "Garden club", [("Bo", "The tomatoes need more sun this year.")] * 3)
    for mid in (budget, other):
        svc.touched(mid)
    hits = svc.search("Who sends the budget?")
    assert hits and {h["meeting_id"] for h in hits} == {budget} and "**budget**" in hits[0]["snippet"].lower()
    out = svc.ask("When is the budget being sent?")
    prompt = llm.calls[0][1]  # the meeting read for the question; then the answer from its facts
    assert "I'll send the Q3 budget by Friday." in prompt and not any("tomatoes" in u for _, u in llm.calls)
    assert out["sources"][0]["meeting_id"] == budget and out["engine"] == "local/test" and "[Budget chat" in out["answer"]
    n = len(llm.calls)
    assert "couldn't find" in svc.ask("What about the zebra migration?")["answer"] and len(llm.calls) == n  # no call


def test_follow_up_questions_carry_the_conversation(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    llm = ScriptedLLM()
    svc = _service(manager, tmp_path, llm)
    budget = _meeting(svc, "Budget chat", [("Ana", "Hello."), ("Sam", "I'll send the Q3 budget by Friday."),
                                           ("Ana", "Thanks.")])
    svc.touched(budget)
    first = svc.ask("Who sends the Q3 budget?")
    # "by when?" shares no word with the meeting: the earlier question finds the passage, the turn goes along
    out = svc.ask("And by when?", history=[{"question": "Who sends the Q3 budget?", "answer": first["answer"]}])
    prompt = llm.calls[-2][1]
    assert "Q: Who sends the Q3 budget?" in prompt and "Q: Who sends the Q3 budget?" in llm.calls[-1][1] and "I'll send the Q3 budget by Friday." in prompt
    assert prompt.index("Earlier in this conversation") < prompt.index("Question: And by when?")
    assert out["sources"] and out["sources"][0]["meeting_id"] == budget
    # narrowed to one meeting (connected apps): the conversation goes along too
    svc.ask("And by when?", meeting_id=budget, history=[{"question": "Who sends it?", "answer": "Sam [00:05]."}])
    assert "Q: Who sends it?" in llm.calls[-1][1] and "A: Sam [00:05]." in llm.calls[-1][1]
    assert ask_mod.history_block([{"question": "", "answer": "x"}]) == ""


def test_answer_buttons_are_only_the_places_it_cites(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    svc = _service(manager, tmp_path, ScriptedLLM())
    budget = _meeting(svc, "Budget chat", [("Ana", "Hello."), ("Sam", "I'll send the Q3 budget."), ("Ana", "Thanks.")])
    garden = _meeting(svc, "Garden club", [("Bo", "The budget for tomatoes is small.")] * 3)
    read = [{"meeting_id": mid, "title": t, "date": "2026-11-24 10:00", "kind": k, "start_s": s, "at": ""}
            for mid, t, k, s in ((budget, "Budget chat", "summary", None), (budget, "Budget chat", "turn", 5.0),
                                 (budget, "Budget chat", "turn", 5.0), (garden, "Garden club", "turn", 0.0))]
    # cited twice, once with a clock time (09:18 is past the end of a 15 s recording), garden never cited
    out = ask_mod.cited_sources(svc.repo, "Sam sends it [Budget chat @ 00:05] [budget chat] [Budget chat @ 09:18].",
                                read)
    assert [(s["meeting_id"], s["start_s"], s["at"]) for s in out] == [(budget, 5.0, "00:05")]
    # nothing cited: one button per meeting read, the timed passage preferred
    out = ask_mod.cited_sources(svc.repo, "Sam sends it.", read)
    assert [(s["meeting_id"], s["start_s"]) for s in out] == [(budget, 5.0), (garden, 0.0)]


def test_outcome_questions_read_the_notes_never_a_whole_transcript(manager, tmp_path) -> None:  # type: ignore[no-untyped-def]
    llm = ScriptedLLM()
    svc = _service(manager, tmp_path, llm)
    garden = _meeting(svc, "Garden club", _long())  # ~62k characters of talk
    svc.repo.update(garden, summary_json='{"summary": "Tomatoes move to the sunny bed.", "decisions": ["Buy stakes"]}')
    svc.touched(garden)
    # no word of the question is in any meeting: the newest meetings' notes are read, not the transcript
    out = svc.ask("What were the takeaways?")
    prompt = llm.calls[-1][1]
    assert "Tomatoes move to the sunny bed." in prompt and "Buy stakes" in prompt and "Point 200" not in prompt
    assert max(len(u) for _, u in llm.calls) < 2 * ask_mod.READ_CHARS  # the talk: only ever a part at a time
    assert {s["meeting_id"] for s in out["sources"]} == {garden} and "whole_transcript" not in out


# ---- end to end over HTTP with a fake Ollama --------------------------------------------------------------
def test_app_summarises_on_this_pc_writes_obsidian_and_answers(tmp_path) -> None:  # type: ignore[no-untyped-def]
    ollama = FakeOllama(models=[])
    vault = tmp_path / "vault"
    vault.mkdir()
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"),
                 pip_local_ai_url=ollama.url)
    with TestClient(create_app(s)) as c:
        svcs = c.app.state.services  # type: ignore[attr-defined]
        st = c.get("/api/v1/settings/meetings").json()
        assert "summary_mode" not in st and st["local_ai"]["running"] and not st["local_ai"]["model_ready"]
        assert c.post("/api/v1/settings/local-ai/pull").status_code == 200  # the user downloads the model
        deadline = time.monotonic() + 10
        while not c.get("/api/v1/settings/meetings").json()["local_ai"]["model_ready"] and time.monotonic() < deadline:
            time.sleep(0.05)
        assert c.put("/api/v1/settings/meetings", json={"obsidian_vault": str(vault)}).json()["obsidian"]["enabled"]
        assert c.put("/api/v1/settings/meetings", json={"obsidian_vault": str(tmp_path / "nope")}).status_code == 404
        svcs.meetings.stt = ScriptedSegmentsSTT([(0.0, 2.0, "Let's start."), (2.2, 4.0, "I'll send the Q3 budget."),
                                                 (4.2, 5.8, "Thanks, bye.")])
        pcm = (np.random.default_rng(0).normal(0, 2000, 16000 * 6)).astype("<i2").tobytes()
        mid = c.post("/api/v1/meetings/import?filename=in.wav&title=Budget%20chat",
                     content=wav_header(len(pcm)) + pcm).json()["id"]
        assert svcs.meetings.wait_idle(30)
        assert c.get(f"/api/v1/meetings/{mid}").json()["summary_status"] == "NONE"  # never summarised by itself
        assert not ollama.chats
        assert c.post(f"/api/v1/meetings/{mid}/summarize").json()["queued"]  # the user presses Generate note
        assert svcs.meetings.wait_idle(30)
        m = c.get(f"/api/v1/meetings/{mid}").json()
        assert m["summary_status"] == "READY" and m["summary_engine"] == "local/gemma4:e4b"
        assert m["summary"]["topics"] == ["Q3 budget", "Client deck"]
        main = next(c for c in ollama.chats if "key_points" in c["format"]["properties"])
        scan = next(c for c in ollama.chats if set(c["format"]["properties"]) == {"decisions", "action_items", "changes"})
        assert main["think"] is True and scan["think"] is False  # careful: thinks once, the scan is quick
        assert main["options"]["num_ctx"] <= 16384 and main["options"]["temperature"] == 0.6
        assert (vault / m["vault_note"]).exists() and (vault / "PIP Meetings/Meetings index.md").exists()
        hits = c.get("/api/v1/meetings/search?q=budget").json()["hits"]
        assert hits[0]["meeting_id"] == mid
        ans = c.post("/api/v1/meetings/ask", json={"question": "Who sends the budget?"}).json()
        assert "Sam" in ans["answer"] and ans["sources"][0]["meeting_id"] == mid
        follow = c.post("/api/v1/meetings/ask", json={"question": "And by when?", "meeting_id": mid, "history": [
            {"question": "Who sends the budget?", "answer": ans["answer"]}]})
        assert follow.status_code == 200 and follow.json()["answer"]
        items =c.get("/api/v1/meetings/actions").json()["items"]
        assert items[0]["task"] == "Send the Q3 budget" and items[0]["meeting_id"] == mid
        usage = c.get("/api/v1/ai/usage").json()["month"]
        assert usage["cost_usd"] == 0 and usage["by_model"][0]["model"] == "local/gemma4:e4b"  # counted, never billed
        ollama.down = True  # a redo while the model is broken: shown on the meeting, no silent switch to Kimi
        assert c.post(f"/api/v1/meetings/{mid}/summarize").json()["queued"]
        assert svcs.meetings.wait_idle(30)
        m = c.get(f"/api/v1/meetings/{mid}").json()
        assert m["summary_status"] == "FAILED" and m["summary"]["title"] == "Budget review"  # the old one stays
        assert c.post("/api/v1/meetings/ask", json={"question": "Who sends the budget?"}).status_code == 503
    ollama.close()


# ---- choosing the local model ---------------------------------------------------------------------------
def test_model_catalog_is_matched_to_the_pc() -> None:
    from service.meetings import models
    laptop = {"gpu": "RTX laptop", "vram_gb": 8.0, "ram_gb": 14.0}
    rows = {r["name"]: r for r in models.listing([{"name": "qwen3:8b", "size": 5_200_000_000}], "qwen3:8b", laptop)["catalog"]}
    assert rows["qwen3:8b"]["fit"] == "gpu" and rows["qwen3:8b"]["installed"] and rows["qwen3:8b"]["in_use"]
    assert rows["qwen3:14b"]["fit"] == "mixed" and rows["qwen3:32b"]["fit"] == "too_big"
    # an 8 GB GPU gets the default (ADR-041), downloaded or not
    assert rows["gemma4:e4b"]["fit"] == "gpu" and rows["gemma4:e4b"]["recommended"] and not rows["qwen3:8b"]["recommended"]
    assert models.listing([], "x", {"gpu": "", "vram_gb": 0, "ram_gb": 16})["recommended"] == "qwen3:4b"  # CPU: small
    assert models.listing([], "x", {"gpu": "big", "vram_gb": 24, "ram_gb": 64})["recommended"] == "qwen3:14b"
    other = models.listing([{"name": "mistral:latest", "size": 0}, {"name": "my-model:q4", "size": 0}], "my-model:q4", laptop)
    assert [(o["name"], o["in_use"]) for o in other["other_installed"]] == [("mistral:latest", False), ("my-model:q4", True)]
    assert {r["name"]: r for r in other["catalog"]}["mistral:7b"]["installed"] is False
    assert models.same_model("mistral", "mistral:latest") and not models.same_model("qwen3:8b", "qwen3:4b")


def test_user_picks_downloads_switches_and_removes_models(tmp_path) -> None:  # type: ignore[no-untyped-def]
    ollama = FakeOllama(models=["gemma4:e4b", "qwen3:8b", "my-model:q4"])
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"),
                 pip_local_ai_url=ollama.url)
    with TestClient(create_app(s)) as c:
        d = c.get("/api/v1/settings/local-ai/models").json()
        assert d["running"] and d["current"] == "gemma4:e4b" and len(d["catalog"]) >= 15
        assert [o["name"] for o in d["other_installed"]] == ["my-model:q4"]
        assert {"gpu", "vram_gb", "ram_gb"} <= set(d["hardware"])
        # download another model and switch to it once it is there
        assert c.post("/api/v1/settings/local-ai/pull", json={"model": "qwen3:4b", "use": True}).status_code == 200
        deadline = time.monotonic() + 10
        while c.get("/api/v1/settings/local-ai/models").json()["pull"]["active"] and time.monotonic() < deadline:
            time.sleep(0.05)
        d = c.get("/api/v1/settings/local-ai/models").json()
        assert d["current"] == "qwen3:4b" and d["pull"]["percent"] == 100
        assert {r["name"]: r for r in d["catalog"]}["qwen3:4b"]["in_use"]
        assert c.post("/api/v1/settings/local-ai/pull", json={"model": "bad name!"}).status_code == 422
        # the model in use can't be removed; another one can
        assert c.delete("/api/v1/settings/local-ai/models?name=qwen3:4b").status_code == 409
        assert c.delete("/api/v1/settings/local-ai/models?name=qwen3:8b").status_code == 200
        assert ollama.deleted == ["qwen3:8b"]
        assert c.delete("/api/v1/settings/local-ai/models?name=qwen3:8b").status_code == 409  # already gone
        # switch to a downloaded model outside the catalog
        assert c.put("/api/v1/settings/meetings", json={"local_ai_model": "my-model:q4"}).json()["local_ai"]["model_ready"]
    ollama.close()


def test_models_without_a_think_switch_still_work() -> None:
    ollama = FakeOllama(models=["llama3.1:8b"])
    ollama.no_think.add("llama3.1:8b")
    ai = LocalAI(ollama.url, "llama3.1:8b")
    assert ai.chat_json("sys", "user", summ.SUMMARY_SCHEMA, "t")["title"] == "Budget review"
    assert "think" not in ollama.chats[-1]
    ai.chat_text("sys", "q", "t")  # remembered: no failed first try any more
    assert len(ollama.chats) == 2 and "think" not in ollama.chats[-1]
    ollama.close()


def test_ask_about_the_day_answers_on_this_pc(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Today's Ask Pipsphere with "this PC": the answer comes back named after the local model (it once crashed after
    the model had answered, by calling the engine name like a function)."""
    ollama = FakeOllama(models=["gemma4:e4b"])
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"),
                 pip_local_ai_url=ollama.url)
    with TestClient(create_app(s)) as c:
        r = c.post("/api/v1/agenda/ask", json={"question": "What's coming up?"})
        assert r.status_code == 200, r.text
        assert r.json()["engine"] == "local/gemma4:e4b"
