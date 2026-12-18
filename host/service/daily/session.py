"""One spoken day summary at a time: read the script, then ask about each of today's meeting action items and act on
the answer (reminder / task / park / dismiss / skip).

Where it is heard and answered ("auto", the default: on PIP whenever PIP is connected):
- on PIP: PIP's speaker, then PIP's own microphone - the LISTEN frame (firmware 1.10+) opens it right after each
  question, hands-free, ending 1.5 s after the answer. The recording comes back as an ANSWER stream and the voice
  pipeline hands its words here instead of planning them (VoicePipeline.answer_hook). Older firmware (or PIP busy:
  ACK DENIED) -> the next voice message is the answer ("Hi ESP" + the answer, or hold KEY). 45 s without one = no
  answer.
- on this PC: the PC's speakers; PIP listens on the PC's microphone right after each question.
Either way the app shows the conversation and has buttons for every answer, and Stop ends it at once.

It can start from the app (Today -> "Read my day"), from a voice message ("summarize my day") or every day at a
time chosen in Settings (prefs daily_summary_time; deferred while a focus timer runs, up to an hour)."""
from __future__ import annotations

import asyncio
import json
import logging
import struct
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .. import errors
from ..device.voice_out import speak_on_device
from ..protocol import AckStatus, FrameType
from . import pc_audio
from .summary import MAX_QUESTIONS, Decision, find_item, gather, question, script, understand

log = logging.getLogger("pip.daily")
PIP_ANSWER_S = 45.0
AUTO_GRACE_MIN = 60
DEFAULT_VOICE = ""  # = PIP's voice (Settings; Piper recommended - speech/light.py)
# PIP's mic for an answer (LISTEN): stop 1.5 s after the answer, give up after 7 s of silence, never past 20 s
LISTEN_MAX_S, LISTEN_QUIET_MS, LISTEN_NO_SPEECH_MS = 20, 1500, 7000
SPEAKER_DRAIN_S = 0.6  # PIP still plays its ~0.5 s buffer after the last chunk is sent (half duplex)


class DaySummary:
    def __init__(self, services: Any) -> None:
        self.s = services
        self.state: dict[str, Any] = {"status": "idle"}
        self._task: asyncio.Task[None] | None = None
        self._answer: asyncio.Future[Decision | None] | None = None
        self._stop = False
        self._auto_done = ""  # the date the timed summary already ran
        # speech made ahead: the next sentence is synthesized while this one plays (Kokoro runs on the CPU)
        self._pre: dict[tuple[str, str], asyncio.Future[Any]] = {}

    # ---- settings ----------------------------------------------------------------------------------------
    def settings(self) -> dict[str, Any]:
        p = self.s.settings.prefs()
        return {"voice": str(p.get("daily_summary_voice") or DEFAULT_VOICE),
                "output": str(p.get("daily_summary_output") or "auto"),
                "time": str(p.get("daily_summary_time") or ""),
                "ask_actions": bool(p.get("daily_summary_ask", True))}

    def voice(self) -> str | None:
        v = self.settings()["voice"]
        if not v:
            return None  # PIP's voice
        if v.startswith("kokoro:"):
            return v if self.s.tts.kokoro.ready else None  # Kokoro not set up yet: Piper's default voice
        return v if v in self.s.tts.voices() else None

    # ---- state -------------------------------------------------------------------------------------------
    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    @property
    def waiting(self) -> bool:
        """A question was asked and no answer has come yet."""
        return self._answer is not None and not self._answer.done()

    def _set(self, **fields: Any) -> None:
        self.state.update(fields)
        if self.state.get("status") in ("done", "stopped", "error"):
            self._archive()
        self.s.hub.publish("daily_summary_updated", self.snapshot())

    def import_old_chats(self) -> int:
        """Readouts saved by earlier versions in day_chats.json (beside the database) move into the chat list once;
        the file is renamed so it is not read again. Removed ones stay removed."""
        db = str(self.s.settings.pip_db_path)
        path = None if db == ":memory:" else Path(db).parent / "day_chats.json"
        if path is None or not path.is_file():
            return 0
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return 0
        rows = data if isinstance(data, list) else (data.get("chats") or []) if isinstance(data, dict) else []
        gone = [str(i) for i in (data.get("forgotten") or [])] if isinstance(data, dict) else []
        for chat_id in gone:
            self.s.chats.delete(chat_id)
        n = 0
        for row in reversed([r for r in rows if isinstance(r, dict) and r.get("id")]):
            n += self.s.chats.put(str(row["id"]), "day", str(row.get("title") or "Your day"), row.get("lines"),
                                  str(row.get("at") or ""), replace=False)
        try:
            path.replace(path.with_name("day_chats.imported.json"))
        except OSError:
            log.warning("could not rename %s after importing it", path.name)
        return n

    def history(self) -> list[dict[str, Any]]:
        """Finished readouts, newest first (the chat list keeps them, chats.py)."""
        return [c for c in self.s.chats.list() if c["kind"] == "day"]

    def forget(self, chat_id: str) -> None:
        self.s.chats.delete(chat_id)

    def _archive(self) -> None:
        """A finished (or stopped) readout joins the chat list under Recent; one the user removed stays removed."""
        started = str(self.state.get("started_at") or "")
        when = ""
        try:
            local = datetime.fromisoformat(started).astimezone(self.s.manager.tz)
            when = f"{local.strftime('%b')} {local.day}"
        except ValueError:
            when = ""
        self.s.chats.put(f"day:{started or 'last'}", "day", f"Your day · {when}" if when else "Your day",
                         self.state.get("lines") or [], started)

    def _line(self, who: str, text: str) -> None:
        self.state.setdefault("lines", []).append({"who": who, "text": text})
        self._set()

    def snapshot(self) -> dict[str, Any]:
        st = dict(self.state)
        st["waiting"] = self.waiting
        return st

    def preview(self) -> dict[str, Any]:
        facts = gather(self.s.manager, self.s.meetings.repo.all_with_summaries(), datetime.now(UTC))
        return {"facts": facts, "script": script(facts, self.settings()["ask_actions"])}

    # ---- control -----------------------------------------------------------------------------------------
    def start(self, output: str | None = None, ask: bool | None = None, source: str = "app") -> dict[str, Any]:
        if self.running:
            raise RuntimeError("A day summary is already being read")
        cfg = self.settings()
        output = output or cfg["output"]
        if output == "auto":
            output = "pip" if self.s.link.linked else "pc"
        if output == "pip" and not self.s.link.linked:
            output = "pc"  # PIP isn't connected: read it here
        if not self.s.tts.can_speak(self.voice()):
            raise RuntimeError("No voice installed: add a Piper voice or set up Kokoro in Settings -> Voice")
        ask = cfg["ask_actions"] if ask is None else ask
        now = datetime.now(UTC)
        facts = gather(self.s.manager, self.s.meetings.repo.all_with_summaries(), now)
        parts = script(facts, ask)
        questions = facts["questions"][:MAX_QUESTIONS] if ask else []
        self._stop = False
        self.state = {"status": "speaking", "output": output, "source": source, "started_at": now.isoformat(),
                      "facts": facts, "script": parts, "questions": questions, "question": None,
                      "answers": [], "lines": [], "error": "", "mic": None}
        loop = self.s.loop or asyncio.get_running_loop()
        self._task = loop.create_task(self._run(parts, questions, output))  # type: ignore[arg-type]
        self._set()
        return self.snapshot()

    def start_threadsafe(self, source: str = "voice") -> None:
        """From the voice pipeline's worker thread ("summarize my day")."""
        if self.s.loop is None:
            return

        def go() -> None:
            try:
                self.start(source=source)
            except RuntimeError as e:
                self.s.manager.set_error("Can't read your day", str(e)[:120])
        self.s.loop.call_soon_threadsafe(go)

    def stop(self) -> None:
        """Thread-safe: ends the speech at the next 20 ms chunk and any open question."""
        self._stop = True
        if self.waiting and self.s.loop is not None:
            self.s.loop.call_soon_threadsafe(self._resolve, Decision("stop"), "stop", "app")
        self._set(status="stopping" if self.running else self.state.get("status", "idle"))

    def answer_text(self, text: str, source: str = "app") -> bool:
        """A spoken/typed answer to the open question. Thread-safe. False if no question is open."""
        if not self.waiting or self.s.loop is None:
            return False
        if not text.strip():  # PIP's mic heard nothing: no answer (asked once more, then left for the app)
            self.s.loop.call_soon_threadsafe(self._no_answer)
            return True
        q = (self.state.get("questions") or [])[self.state.get("question") or 0]
        dec = understand(text, q, datetime.now(UTC), self.s.manager.tz)
        self.s.loop.call_soon_threadsafe(self._resolve, dec, text, source)
        return True

    def _no_answer(self) -> None:
        if self._answer is not None and not self._answer.done():
            self._answer.set_result(None)

    def decide(self, action: str, day: str | None = None, hhmm: str | None = None) -> bool:
        """An answer by button in the app (date/time already chosen there)."""
        if not self.waiting or self.s.loop is None:
            return False
        q = self.state["questions"][self.state["question"]]
        if action in ("reminder", "task"):
            text = ("remind me" if action == "reminder" else "make it a task") if not day else \
                f"{'task ' if action == 'task' else ''}{day} at {hhmm or q.get('due_time') or '09:00'}"
            dec = understand(text, q, datetime.now(UTC), self.s.manager.tz)
            if day:  # the app's own date picker: exact, no parsing needed
                dec = Decision(action, day, hhmm or q.get("due_time") or "09:00", dec.said)
                dec.said = _said(dec, self.s.manager.tz)
        else:
            dec = {"skip": Decision("skip", said="Skipped. It stays in the app."),
                   "dismiss": Decision("dismiss", said="Okay, dropped."),
                   "park": Decision("park", said="Parked for later."),
                   "stop": Decision("stop", said="Okay, I'll stop here.")}.get(action, Decision("unclear"))
        assert self.s.loop is not None
        self.s.loop.call_soon_threadsafe(self._resolve, dec, action, "app")
        return True

    def _resolve(self, dec: Decision, text: str, source: str) -> None:
        if self._answer is not None and not self._answer.done():
            label = {"reminder": "Remind me", "task": "Make it a task", "park": "Park it", "dismiss": "Not mine",
                     "skip": "Skip", "stop": "Stop"}.get(text)  # a button in the app
            self._line("you", label or text)
            self._answer.set_result(dec)

    # ---- the run -----------------------------------------------------------------------------------------
    def _prefetch(self, text: str, output: str) -> None:
        """Start making `text` now, so it is ready when its turn comes."""
        if (text, output) not in self._pre and not self._stop:
            fn = self.s.tts.synthesize_pcm if output == "pip" else self.s.tts.synthesize_native
            self._pre[(text, output)] = asyncio.ensure_future(asyncio.to_thread(fn, text, self.voice()))

    async def _synth(self, text: str, output: str) -> Any:
        """16 kHz PCM for PIP, (pcm, rate) for the PC - made ahead if it was prefetched."""
        fut = self._pre.pop((text, output), None)
        if fut is None:
            fn = self.s.tts.synthesize_pcm if output == "pip" else self.s.tts.synthesize_native
            return await asyncio.to_thread(fn, text, self.voice())
        return await fut

    async def _say(self, text: str, output: str, then: str | None = None) -> None:
        """Say text; `then` (the next sentence) is synthesized while this one plays."""
        if self._stop:
            return
        self._line("pip", text)
        try:
            if output == "pip":
                pcm = await self._synth(text, output)
                if then:
                    self._prefetch(then, output)
                if not await speak_on_device(self.s.link, pcm, lambda: not self._stop):
                    if not self._stop and not self.s.link.linked:  # PIP went away mid-summary: carry on here
                        self.state["output"] = "pc"
                        await self._say_pc(text)
            else:
                await self._say_pc(text, then)
        except Exception as e:
            errors.report(self.s.db, "daily", "Day summary speech failed", str(e), e)
            self._set(error=str(e)[:160])

    async def _say_pc(self, text: str, then: str | None = None) -> None:
        pcm, rate = await self._synth(text, "pc")
        if then:
            self._prefetch(then, "pc")
        await asyncio.to_thread(pc_audio.play, pcm, rate, lambda: not self._stop)

    async def _open_pip_mic(self) -> bool:
        """LISTEN: PIP records the answer itself. False on older firmware (UNKNOWN_TYPE) or when PIP is busy."""
        await asyncio.sleep(SPEAKER_DRAIN_S)
        if self._stop or not self.s.link.linked:
            return False
        status = await self.s.link.request(FrameType.LISTEN, struct.pack("<HHHH", LISTEN_MAX_S, LISTEN_QUIET_MS,
                                                                         LISTEN_NO_SPEECH_MS, 0))
        if status != AckStatus.OK:
            log.info("PIP did not open its mic (ACK %s): the answer comes by wake word or KEY", status)
        return status == AckStatus.OK

    async def _ask(self, output: str) -> Decision | None:
        loop = asyncio.get_running_loop()
        self._answer = loop.create_future()
        listener: asyncio.Task[None] | None = None
        if output == "pip":  # the future exists first: an answer recorded by PIP can't arrive too early
            self.state["mic"] = "pip" if await self._open_pip_mic() else "wake"
        else:
            self.state["mic"] = "pc"
        self._set(status="listening")
        if output == "pc":
            async def hear() -> None:
                try:
                    await asyncio.sleep(0.25)  # the speaker's tail
                    pcm = await asyncio.to_thread(pc_audio.listen, lambda: self.waiting and not self._stop)
                    text = await asyncio.to_thread(self.s.stt.transcribe, pcm) if pcm else ""
                except Exception as e:
                    errors.report(self.s.db, "daily", "Listening on the PC microphone failed", str(e), e)
                    text = ""
                if self._answer is not None and not self._answer.done():
                    if text:
                        q = self.state["questions"][self.state["question"]]
                        self._resolve(understand(text, q, datetime.now(UTC), self.s.manager.tz), text, "pc")
                    else:
                        self._answer.set_result(None)
            listener = loop.create_task(hear())
        try:
            return await asyncio.wait_for(asyncio.shield(self._answer), None if output == "pc" else PIP_ANSWER_S)
        except TimeoutError:
            return None
        finally:
            if not self._answer.done():
                self._answer.cancel()
            if listener is not None:
                listener.cancel()
            self._set(status="speaking")

    def _apply(self, q: dict[str, Any], dec: Decision) -> str:
        """Make what was chosen. Returns what PIP says back."""
        mid = q["meeting_id"]
        try:
            m = self.s.meetings.repo.get(mid) or {}
            i = find_item((m.get("summary") or {}).get("action_items") or [], q)
            if i is None:
                return "That one was already decided in the app."
            if dec.action in ("reminder", "task", "park"):
                made = self.s.meetings.convert_actions(mid, [{"index": i, "as": dec.action, "date": dec.day,
                                                              "time": dec.hhmm}])
                if not made:
                    return "That one was already decided in the app."
            elif dec.action == "dismiss":
                self.s.meetings.update_action(mid, i, status="dismissed")
        except Exception as e:
            errors.report(self.s.db, "daily", "Day summary couldn't save an answer", str(e), e, action=dec.action)
            return "Sorry, I couldn't save that one. It's still in the app."
        self.state["answers"].append({"index": self.state["question"], "action": dec.action, "date": dec.day,
                                      "time": dec.hhmm})
        return dec.said

    async def _run(self, parts: list[str], questions: list[dict[str, Any]], output: str) -> None:
        try:
            self._pre.clear()
            today = datetime.now(UTC).astimezone(self.s.manager.tz).date()
            first_q = question(questions[0], today, 1, len(questions)) if questions else None
            for i, p in enumerate(parts):
                await self._say(p, output, parts[i + 1] if i + 1 < len(parts) else first_q)
                output = self.state["output"]
            for k, q in enumerate(questions):
                if self._stop:
                    break
                self._set(question=k)
                if output == "pip":
                    self.s.manager.set_ack(f"Reminder? {q['task']}")
                    self.s.manager.changed()
                text, tries = question(q, today, k + 1, len(questions)), 0
                while not self._stop:
                    await self._say(text, output)
                    dec = await self._ask(output)
                    if self._stop or (dec is not None and dec.action == "stop"):
                        self._stop = True
                        break
                    if dec is None or dec.action == "unclear":
                        tries += 1
                        if tries >= 2:
                            await self._say("I'll leave that one in the app.", output)
                            break
                        text = ("I didn't hear an answer. " if dec is None else "Sorry, I didn't catch that. ") + (
                            "Say 'Hi ESP' and a day like 'Friday at 10', or 'skip'." if self.state.get("mic") == "wake"
                            else "Say a day like 'Friday at 10', 'yes', 'task', 'not mine' or 'skip'.")
                        continue
                    await self._say(self._apply(q, dec), output)
                    break
            closing = "Okay, stopped. Everything else is in the app." if self._stop else _closing()
            self._stop = False
            await self._say(closing, output)
            self._set(status="done", question=None, finished_at=datetime.now(UTC).isoformat())
        except asyncio.CancelledError:
            self._set(status="stopped", question=None)
            raise
        except Exception as e:
            errors.report(self.s.db, "daily", "Day summary failed", str(e), e)
            self._set(status="error", error=str(e)[:160], question=None)

    # ---- the timed summary -------------------------------------------------------------------------------
    def tick(self, now: datetime | None = None) -> None:
        cfg = self.settings()
        if not cfg["time"] or self.running:
            return
        local = (now or datetime.now(UTC)).astimezone(self.s.manager.tz)
        today = local.date().isoformat()
        if self._auto_done == today:
            return
        at = local.replace(hour=int(cfg["time"][:2]), minute=int(cfg["time"][3:5]), second=0, microsecond=0)
        if not at <= local <= at + timedelta(minutes=AUTO_GRACE_MIN):
            return
        busy = self.s.manager.timer.state == "RUNNING" or self.s.manager.overlay is not None \
            or self.s.manager.ringing or self.s.pc_recorder.active or self.s.meetings.recording()
        if busy:
            return  # focus, a recording, an alarm: try again next second, for up to an hour
        self._auto_done = today
        try:
            self.start(source="timer")
        except RuntimeError as e:
            log.warning("timed day summary skipped: %s", e)


def _said(dec: Decision, tz: Any) -> str:
    from datetime import date

    from .summary import dot, spoken_day, spoken_time

    today = datetime.now(UTC).astimezone(tz).date()
    when = spoken_day(date.fromisoformat(dec.day or today.isoformat()), today)
    if dec.action == "task":
        return f"Planned as a task for {when}."
    return dot(f"Reminder set for {when} at {spoken_time(dec.hhmm or '09:00')}")


def _closing() -> str:
    h = datetime.now().hour
    return "That's your day. Rest well." if h >= 17 else "That's everything for now. Have a good rest of the day."

