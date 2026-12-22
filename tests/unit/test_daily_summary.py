"""The spoken day summary (daily/): today's facts and tomorrow's items, the script PIP reads, how spoken answers to
"Reminder?" are understood, and a whole session over the API (speech and the PC microphone replaced by stand-ins)
that turns today's meeting action items into a reminder, a dismissal and a skip."""
from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
from fastapi.testclient import TestClient
from service.config import Settings
from service.daily import pc_audio
from service.daily.summary import gather, question, script, understand, wants_summary
from service.main import create_app

TZ = ZoneInfo("America/Toronto")
MON = datetime(2026, 11, 23, 18, 30, tzinfo=TZ)  # Monday evening
Q = {"meeting_id": "m1", "meeting": "Weekly sync", "index": 0, "task": "Send the budget", "owner": "Alex",
     "mine": True, "due": "Friday", "due_date": "2026-11-27", "due_time": None}


def test_spoken_answers_become_decisions() -> None:
    def d(text: str) -> tuple[str, str | None, str | None]:
        r = understand(text, Q, MON, TZ)
        return r.action, r.day, r.hhmm

    assert d("Friday at 10") == ("reminder", "2026-11-27", "10:00")
    assert d("remind me tomorrow") == ("reminder", "2026-11-24", "09:00")
    assert d("tomorrow at 3") == ("reminder", "2026-11-24", "15:00")  # "at 3" with no am/pm: the afternoon
    assert d("yes please") == ("reminder", "2026-11-27", "09:00")  # its own due date
    assert d("next Monday") == ("reminder", "2026-11-30", "09:00")
    assert d("at 9") == ("reminder", "2026-11-24", "09:00")  # said in the evening: tomorrow at 9
    assert d("make it a task for Wednesday") == ("task", "2026-11-25", "09:00")
    assert d("task") == ("task", "2026-11-27", "09:00")
    assert d("not mine")[0] == "dismiss" and d("drop it")[0] == "dismiss"
    assert d("park it")[0] == "park"
    assert d("skip")[0] == "skip" and d("no")[0] == "skip" and d("later")[0] == "skip"
    assert d("stop")[0] == "stop" and d("that's all")[0] == "stop"
    assert d("purple elephant")[0] == "unclear" and d("")[0] == "unclear"
    no_date = {**Q, "due_date": None}
    assert understand("yes", no_date, MON, TZ).day == "2026-11-24"  # no due date: tomorrow morning
    said = understand("Friday at 10", Q, MON, TZ).said
    assert said == "Reminder set for Friday at 10 a.m."


def test_asking_for_the_summary_by_voice() -> None:
    assert wants_summary("summarize my day") and wants_summary("Can you give me a recap of today?")
    assert wants_summary("daily summary please") and wants_summary("how was my day")
    assert not wants_summary("write the summary for the day report and send it to the team by Friday afternoon ok")
    assert not wants_summary("plan my day")


def test_facts_script_and_questions(manager) -> None:  # type: ignore[no-untyped-def]
    today = MON.date().isoformat()
    tomorrow = (MON.date() + timedelta(days=1)).isoformat()
    t1 = manager.tasks.create_task("Write the report", [{"title": "Outline", "duration_min": 10}], today, "America/Toronto")
    manager.tasks.create_task("Clean the desk", [{"title": "Clear it", "duration_min": 10}], today, "America/Toronto")
    manager.tasks.update_task(t1, status="COMPLETED")
    manager.tasks.create_task("Call the plumber", [{"title": "Call", "duration_min": 5}], tomorrow, "America/Toronto",
                              start_hhmm="09:30")
    manager.tasks.add_reminder("Bring the parcel", "2026-11-24T20:00:00Z", "America/Toronto")
    meeting = {"id": "m1", "title": "Weekly sync", "started_at": "2026-11-23T15:00:00Z", "timezone": "America/Toronto",
               "summary": {"outcome": "The team agreed to move the launch. More later.", "decisions": [{"decision": "x"}],
                           "action_items": [
                               {"task": "Book the room", "owner": "Lee", "mine": False, "status": "new"},
                               {"task": "Send the budget", "owner": "Alex", "mine": True, "status": "new",
                                "due_date": tomorrow, "due_time": "11:00"},
                               {"task": "Old one", "owner": "Alex", "mine": True, "status": "reminder"}]}}
    older = {"id": "m0", "title": "Kickoff", "started_at": "2026-11-20T15:00:00Z", "timezone": "America/Toronto",
             "summary": {"action_items": [{"task": "Draft the plan", "owner": None, "status": "new",
                                           "due_date": tomorrow}]}}
    f = gather(manager, [meeting, older], MON.astimezone(UTC))
    assert [t["title"] for t in f["today"]["done"]] == ["Write the report"]
    assert [t["title"] for t in f["today"]["open"]] == ["Clean the desk"]
    assert f["meetings"][0]["outcome"] == "The team agreed to move the launch"
    # mine first, other people's after; decided ones are not asked again
    assert [q["task"] for q in f["questions"]] == ["Send the budget", "Book the room"]
    titles = [i["title"] for i in f["tomorrow"]["items"]]
    assert titles == ["Call the plumber", "Bring the parcel", "Draft the plan"]  # 09:30, 15:00, then untimed
    parts = script(f)
    text = " ".join(parts)
    assert parts[0].startswith("Here's your day, Monday. You finished 1 of 2 tasks: Write the report.")
    assert "Still open: Clean the desk." in text and "Meeting: Weekly sync." in text
    assert "Coming up tomorrow, Tuesday: at 9:30 a.m., Call the plumber; at 3 p.m., reminder: Bring the parcel;" in text
    assert "2 action items with no reminder yet" in text
    q = question(f["questions"][0], MON.date(), 1, 2)
    assert q == "1 of 2. From Weekly sync: Send the budget. Due tomorrow at 11 a.m. Reminder?"
    assert "That one is Lee's." in question(f["questions"][1], MON.date(), 2, 2)
    assert "is clear so far" in script({**f, "tomorrow": {**f["tomorrow"], "items": []}})[-2]


def test_a_whole_summary_read_on_the_pc(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    played: list[int] = []

    def fake_play(pcm, rate, keep_going):  # type: ignore[no-untyped-def]
        played.append(int(pcm.size))
        return True

    def fake_listen(keep_going, **_):  # type: ignore[no-untyped-def]
        while keep_going():  # nobody speaks into the PC microphone: the answers come from the app
            time.sleep(0.01)
        return b""

    monkeypatch.setattr(pc_audio, "play", fake_play)
    monkeypatch.setattr(pc_audio, "listen", fake_listen)
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"),
                 pip_voices_dir=str(tmp_path / "voices"))
    with TestClient(create_app(s)) as c:
        svcs = c.app.state.services  # type: ignore[attr-defined]
        assert c.post("/api/v1/daily-summary/start", json={"output": "pc"}).status_code == 409  # no voice yet
        svcs.tts.can_speak = lambda voice=None: True
        svcs.tts.synthesize_native = lambda text, voice=None, length_scale=None: (np.zeros(160, np.int16), 16000)
        repo = svcs.meetings.repo
        mid = repo.create("Weekly sync", datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "America/Toronto", "",
                          status="READY")
        svcs.meetings._save_summary(mid, {
            "title": "Weekly sync", "summary": "Budget and room.", "outcome": "Budget approved.", "decisions": [],
            "topics": [], "action_items": [{"task": "Send the Q3 budget", "owner": None, "due": None},
                                           {"task": "Book the client room", "owner": None, "due": None},
                                           {"task": "Check the old migration", "owner": None, "due": None}]},
            "local/test")
        pv = c.get("/api/v1/daily-summary").json()["preview"]
        assert len(pv["facts"]["questions"]) == 3 and pv["script"][0].startswith("Here's your day")

        st = c.post("/api/v1/daily-summary/start", json={"output": "pc"}).json()
        assert st["status"] == "speaking" and st["output"] == "pc"
        assert c.post("/api/v1/daily-summary/start", json={"output": "pc"}).status_code == 409  # one at a time

        def wait_question(k: int) -> dict:  # type: ignore[type-arg]
            for _ in range(300):
                st = c.get("/api/v1/daily-summary?preview=false").json()["session"]
                if st.get("waiting") and st.get("question") == k:
                    return st
                time.sleep(0.01)
            raise AssertionError(f"question {k} never asked: {st}")

        wait_question(0)
        assert c.post("/api/v1/daily-summary/answer", json={"text": "tomorrow at 10"}).json() == {"ok": True}
        wait_question(1)
        assert c.post("/api/v1/daily-summary/answer", json={"action": "dismiss"}).status_code == 200
        wait_question(2)
        c.post("/api/v1/daily-summary/answer", json={"text": "purple elephant"})  # not understood: asked again
        time.sleep(0.1)
        wait_question(2)
        c.post("/api/v1/daily-summary/answer", json={"action": "skip"})
        for _ in range(300):
            st = c.get("/api/v1/daily-summary?preview=false").json()["session"]
            if st["status"] == "done":
                break
            time.sleep(0.01)
        assert st["status"] == "done", st
        assert [a["action"] for a in st["answers"]] == ["reminder", "dismiss", "skip"]
        assert any("Reminder set for tomorrow at 10 a.m." in ln["text"] for ln in st["lines"])
        assert any("didn't catch" in ln["text"] for ln in st["lines"])
        items = repo.get(mid)["summary"]["action_items"]
        assert [a["status"] for a in items] == ["reminder", "dismissed", "new"]
        rem = svcs.manager.tasks.get_reminder(items[0]["ref_id"]) if hasattr(svcs.manager.tasks, "get_reminder") \
            else next(r for r in svcs.manager.tasks.reminders() if r["id"] == items[0]["ref_id"])
        due = datetime.strptime(rem["due_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC).astimezone(svcs.manager.tz)
        assert due.strftime("%H:%M") == "10:00" and due.date() == datetime.now(svcs.manager.tz).date() + timedelta(days=1)
        assert len(played) >= 6  # script parts, three questions, a re-ask, replies, the closing line
        assert c.post("/api/v1/daily-summary/answer", json={"text": "Friday"}).status_code == 409  # nothing open


def test_stop_ends_it_at_once(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(pc_audio, "play", lambda pcm, rate, keep_going: True)
    monkeypatch.setattr(pc_audio, "listen", lambda keep_going, **_: (time.sleep(0.05), b"")[1] if keep_going() else b"")
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"))
    with TestClient(create_app(s)) as c:
        svcs = c.app.state.services  # type: ignore[attr-defined]
        svcs.tts.can_speak = lambda voice=None: True
        svcs.tts.synthesize_native = lambda text, voice=None, length_scale=None: (np.zeros(16, np.int16), 16000)
        svcs.meetings._save_summary(svcs.meetings.repo.create(
            "Sync", datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "America/Toronto", "", status="READY"),
            {"title": "Sync", "summary": "x", "decisions": [], "topics": [],
             "action_items": [{"task": "One thing", "owner": None, "due": None}]}, "local/test")
        c.post("/api/v1/daily-summary/start", json={"output": "pc"})
        c.post("/api/v1/daily-summary/stop")
        for _ in range(300):
            st = c.get("/api/v1/daily-summary?preview=false").json()["session"]
            if st["status"] == "done":
                break
            time.sleep(0.01)
        assert st["status"] == "done" and st["answers"] == []


def test_daily_summary_settings(tmp_path) -> None:  # type: ignore[no-untyped-def]
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"),
                 pip_voices_dir=str(tmp_path / "voices"))
    with TestClient(create_app(s)) as c:
        assert c.get("/api/v1/daily-summary?preview=false").json()["settings"]["time"] == ""
        r = c.put("/api/v1/settings/daily-summary", json={"time": "17:30", "output": "pc", "voice": "kokoro:bf_emma"})
        assert r.json() == {"voice": "kokoro:bf_emma", "output": "pc", "time": "17:30", "ask_actions": True}
        assert c.put("/api/v1/settings/daily-summary", json={"time": "25:00"}).status_code == 422
        assert c.put("/api/v1/settings/daily-summary", json={"voice": "nobody"}).status_code == 404
        v = c.get("/api/v1/settings/voices").json()
        assert v["piper"] == [] and "af_heart" in v["kokoro"]["voices"]


def test_voice_messages_start_it_and_answer_it(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """On PIP the answer is the next voice message (wake word or KEY): it is not planned, it answers the question."""
    monkeypatch.setattr(pc_audio, "play", lambda pcm, rate, keep_going: True)

    def quiet(keep_going, **_):  # type: ignore[no-untyped-def]
        while keep_going():
            time.sleep(0.01)
        return b""

    monkeypatch.setattr(pc_audio, "listen", quiet)
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"))
    with TestClient(create_app(s)) as c:
        svcs = c.app.state.services  # type: ignore[attr-defined]
        svcs.tts.can_speak = lambda voice=None: True
        svcs.tts.synthesize_native = lambda text, voice=None, length_scale=None: (np.zeros(16, np.int16), 16000)
        heard = {"text": "summarize my day"}
        svcs.stt.transcribe = lambda pcm: heard["text"]
        planned: list[str] = []
        svcs.voice.process_text = lambda text, *a, **k: planned.append(text)  # never reached in this test
        mid = svcs.meetings.repo.create("Sync", datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "America/Toronto",
                                        "", status="READY")
        svcs.meetings._save_summary(mid, {"title": "Sync", "summary": "x", "decisions": [], "topics": [],
                                          "action_items": [{"task": "One thing", "owner": None, "due": None}]},
                                    "local/test")

        def say(stream: int) -> None:
            svcs.voice.start(stream, 5)  # after the wake word (AUTO)
            svcs.voice.data(stream, b"\0\0" * 1600)
            svcs.voice.end(stream, 1600)

        say(1)  # "summarize my day" starts the summary (PIP isn't linked here, so it is read on the PC)
        for _ in range(300):
            st = c.get("/api/v1/daily-summary?preview=false").json()["session"]
            if st.get("waiting"):
                break
            time.sleep(0.01)
        assert st["source"] == "voice" and st["waiting"]
        heard["text"] = "park it"
        say(2)  # the next voice message answers the question
        for _ in range(300):
            st = c.get("/api/v1/daily-summary?preview=false").json()["session"]
            if st["status"] == "done":
                break
            time.sleep(0.01)
        assert [a["action"] for a in st["answers"]] == ["park"] and planned == []
        assert svcs.meetings.repo.get(mid)["summary"]["action_items"][0]["status"] == "parked"


def test_on_pip_its_own_speaker_and_microphone_are_used(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """With PIP connected ("auto"), PIP speaks and, after each question, the LISTEN frame opens PIP's own mic. The
    answer comes back as an ANSWER stream (activity 6). Old firmware (UNKNOWN_TYPE): "Hi ESP" + the answer instead."""
    import struct

    from service.daily import session as daily_session
    from service.protocol import AckStatus, FrameType

    spoken: list[str] = []

    async def fake_speak(link, pcm, keep_going=None):  # type: ignore[no-untyped-def]
        return True

    monkeypatch.setattr(daily_session, "speak_on_device", fake_speak)
    monkeypatch.setattr(daily_session, "SPEAKER_DRAIN_S", 0.0)
    monkeypatch.setattr(pc_audio, "play", lambda *a, **k: (_ for _ in ()).throw(AssertionError("PC speakers used")))
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"))
    with TestClient(create_app(s)) as c:
        svcs = c.app.state.services  # type: ignore[attr-defined]
        svcs.link.linked = True  # no transport in tests: PIP "connected"
        svcs.tts.can_speak = lambda voice=None: True
        orig = svcs.tts.synthesize_pcm
        svcs.tts.synthesize_pcm = lambda text, voice=None, length_scale=None: (spoken.append(text), np.zeros(16, np.int16))[1]
        sent: list[tuple[int, bytes]] = []
        acks = [AckStatus.OK, AckStatus.OK, AckStatus.UNKNOWN_TYPE, AckStatus.UNKNOWN_TYPE]

        async def fake_request(ftype, payload=b"", timeout=5.0):  # type: ignore[no-untyped-def]
            sent.append((ftype, payload))
            return acks.pop(0)

        svcs.link.request = fake_request
        heard = {"text": ""}
        svcs.stt.transcribe = lambda pcm: heard["text"]
        mid = svcs.meetings.repo.create("Sync", datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "America/Toronto",
                                        "", status="READY")
        svcs.meetings._save_summary(mid, {"title": "Sync", "summary": "x", "decisions": [], "topics": [], "action_items": [
            {"task": "First thing", "owner": None, "due": None}, {"task": "Second thing", "owner": None, "due": None}]},
            "local/test")

        def session() -> dict:  # type: ignore[type-arg]
            return c.get("/api/v1/daily-summary?preview=false").json()["session"]

        def wait(cond, what: str) -> dict:  # type: ignore[no-untyped-def, type-arg]
            for _ in range(400):
                st = session()
                if cond(st):
                    return st
                time.sleep(0.01)
            raise AssertionError(f"{what}: {st}")

        def pip_records(stream: int, activity: int, text: str) -> None:
            heard["text"] = text
            svcs.voice.start(stream, activity)
            svcs.voice.data(stream, b"\0\0" * 1600)
            svcs.voice.end(stream, 1600)

        st = c.post("/api/v1/daily-summary/start", json={}).json()  # default output "auto" -> PIP (it is linked)
        assert st["output"] == "pip"
        st = wait(lambda s: s.get("waiting") and s.get("mic") == "pip", "PIP's mic never opened")
        assert sent[0] == (FrameType.LISTEN, struct.pack("<HHHH", 20, 1500, 7000, 0))
        pip_records(11, 6, "")  # PIP heard nothing (its own 7 s limit): asked once more, mic opened again
        wait(lambda s: s.get("waiting") and len(sent) == 2, "not asked again")
        assert any("didn't hear an answer" in t for t in spoken)
        pip_records(12, 6, "tomorrow at 10")  # recorded by PIP's mic: activity 6 = ANSWER
        # question 2: this PIP's firmware is older (no LISTEN): the answer comes after the wake word instead
        st = wait(lambda s: s.get("waiting") and s.get("question") == 1 and s.get("mic") == "wake", "no fallback")
        pip_records(13, 5, "not mine")
        st = wait(lambda s: s["status"] == "done", "never finished")
        assert [a["action"] for a in st["answers"]] == ["reminder", "dismiss"]
        assert [a["status"] for a in svcs.meetings.repo.get(mid)["summary"]["action_items"]] == ["reminder", "dismissed"]
        svcs.tts.synthesize_pcm = orig
        # an ANSWER stream that arrives when no question waits is never planned as a brain dump
        planned: list[str] = []
        svcs.voice.process_text = lambda text, *a, **k: planned.append(text)
        pip_records(14, 6, "Friday at 10")
        time.sleep(0.3)
        assert planned == []


def test_pips_voice_can_be_a_kokoro_voice(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Settings -> PIP's voice: everything said without naming a voice uses it; a Kokoro failure falls back to Piper
    (no loop), and Kokoro's 24 kHz audio is filtered before it is brought down to PIP's 16 kHz."""
    from service.speech.kokoro import KokoroVoice
    from service.speech.tts import TextToSpeech, resample

    said: list[str] = []

    def fake_kokoro(self, text, voice="af_heart", speed=1.0):  # type: ignore[no-untyped-def]
        said.append(voice)
        if text == "fail":
            raise RuntimeError("no")
        return np.full(2400, 1000, dtype=np.int16), 24000

    monkeypatch.setattr(KokoroVoice, "ready", property(lambda self: True))
    monkeypatch.setattr(KokoroVoice, "synthesize", fake_kokoro)
    tts = TextToSpeech("", tmp_path / "voices", "kokoro:bf_emma")
    monkeypatch.setattr(TextToSpeech, "_piper", lambda self, text, voice, ls: np.zeros(160, dtype=np.int16))
    assert tts.synthesize_pcm("hello").size == 1600 and said == ["bf_emma"]  # 0.1 s at 16 kHz
    assert tts.synthesize_pcm("fail").size == 160  # Piper spoke instead
    assert tts.synthesize_native("hi", "kokoro:af_heart")[1] == 24000 and said[-1] == "af_heart"
    tts.ai_busy = lambda: True
    assert tts.synthesize_native("hi", "kokoro:af_heart")[1] == 24000  # without Piper, Kokoro is the only voice
    monkeypatch.setattr(TextToSpeech, "enabled", property(lambda self: True))
    # a meeting is being summarised: Kokoro steps aside, the light voice speaks
    n = len(said)
    assert tts.synthesize_native("hi", "kokoro:af_heart")[1] == 16000 and tts.synthesize_pcm("x").size == 160
    assert len(said) == n

    t = np.arange(24000) / 24000
    hiss = (8000 * np.sin(2 * np.pi * 10000 * t)).astype(np.int16)  # above PIP's 8 kHz Nyquist frequency
    assert np.abs(resample(hiss, 24000)[200:-200]).max() < 400  # filtered, not folded into the voice
    voice = (8000 * np.sin(2 * np.pi * 400 * t)).astype(np.int16)
    assert np.abs(resample(voice, 24000)).max() > 7500

    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"),
                 pip_voices_dir=str(tmp_path / "voices"))
    with TestClient(create_app(s)) as c:
        assert c.put("/api/v1/settings/preferences", json={"speech_voice": "kokoro:nobody"}).status_code == 404
        r = c.put("/api/v1/settings/preferences", json={"speech_voice": "kokoro:bf_emma",
                                                         "alarm_voice_female": "kokoro:bf_emma"}).json()
        assert r["speech_voice"] == "kokoro:bf_emma" and "kokoro:bf_emma" in r["kokoro_voices"]
        assert r["alarm_voice_female"] == "kokoro:bf_emma"
        assert c.app.state.services.tts.default_voice == "kokoro:bf_emma"
    with TestClient(create_app(s)) as c:  # kept across restarts
        assert c.get("/api/v1/settings").json()["speech_voice"] == "kokoro:bf_emma"
        svcs = c.app.state.services
        assert svcs.tts.ai_busy() is False
        svcs.meetings._busy_kind = "summarize"
        assert svcs.tts.ai_busy() is True  # wired to the meetings worker
        svcs.meetings._busy_kind = ""
        # the day summary speaks with PIP's voice unless it names its own
        assert c.get("/api/v1/daily-summary?preview=false").json()["settings"]["voice"] == ""
        assert svcs.daily.voice() is None
        assert c.put("/api/v1/settings/daily-summary", json={"voice": ""}).status_code == 200
