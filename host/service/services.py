"""Service container: wires storage, state, planner, speech, alarms, device link and the WS hub."""
from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from . import errors, paths
from .access.apps import AppKeys
from .access.lan import LanServer
from .access.webhooks import Webhooks
from .ai_cost import CostMeter
from .alarms.audio import AlarmAudio
from .alarms.nudges import NudgeScheduler
from .alarms.scheduler import AlarmScheduler
from .api.ws import WsHub
from .calendar.agenda import day_window
from .calendar_sync.sync import CalendarSync
from .capture.pc import PcRecorder
from .capture.stream import StreamRecorder
from .chats import ChatStore
from .config import Settings
from .daily import summary as daily_summary
from .daily.session import DaySummary
from .device.firmware import FirmwareUpdater
from .device.link import DeviceLink, make_transport
from .device.voice_out import speak_on_device, speech_turn
from .library import Library
from .meetings.aliases import Aliases
from .meetings.local_ai import DEFAULT_MODEL as LOCAL_AI_MODEL
from .meetings.local_ai import LocalAI
from .meetings.obsidian import DEFAULT_FOLDER, ObsidianVault
from .meetings.service import MeetingService
from .meetings.vectors import EMBED_MODEL, VectorIndex
from .meetings.voice_embed import MODELS as SPEAKER_MODELS
from .meetings.voice_embed import embedder as speaker_embedder
from .notes.recording import NoteRecorder
from .notes.store import NoteStore
from .notes.tutorial import seed_tutorial
from .notes.voice import VoiceNotes
from .planner import PlannerError, TaskPlanner, make_planner, resolve_model
from .protocol import FrameType
from .reports.report import ErrorReports, Problems
from .speech.gpu_pack import GpuPack
from .speech.parakeet import NAME as PARAKEET
from .speech.pipeline import VoicePipeline
from .speech.piper_engine import PiperEngine
from .speech.stt import SpeechToText
from .speech.tts import TextToSpeech
from .speech.voice_pack import VoicePack
from .state.manager import DeviceStateManager
from .storage.db import Database
from .tags import TagRepo
from .transport import AwayListener, DeviceTransport
from .transport.away import AWAY_PORT
from .updates.manifest import DEFAULT_FEED, ISSUES_URL
from .updates.updater import Updater, quiet_state_of
from .weather import WeatherService

log = logging.getLogger("pip.services")
# Piper voices for spoken wake-ups, best first (only installed ones are used)
ALARM_VOICES = {"female": ["en_GB-jenny_dioco-medium", "en_US-hfc_female-medium", "en_US-lessac-medium"],
                "male": ["en_US-ryan-medium", "en_US-lessac-medium"]}


class Services:
    def __init__(self, settings: Settings, transport: DeviceTransport | None | str = "config") -> None:
        self.settings = settings
        self.db = Database(settings.pip_db_path)
        self.manager = DeviceStateManager(self.db, settings.pip_timezone)
        self.hub = WsHub()
        self.manager.subscribe(self.hub.publish)
        self.stt = SpeechToText(settings.pip_stt_model)
        data_dir = Path(settings.pip_db_path).parent if settings.pip_db_path != ":memory:" else Path(settings.pip_voices_dir).parent
        self.gpu_pack = GpuPack(data_dir / "gpu")
        self.restart_app: Callable[[], None] | None = None  # set by the desktop app (service/desktop.py)
        self.show_window: Callable[[], object] | None = None  # the same: bring the window up (an alarm rings here)
        self.tts = TextToSpeech(settings.piper_voice(), Path(settings.pip_voices_dir),
                                str(settings.prefs().get("speech_voice") or ""), PiperEngine(data_dir / "piper"))
        self.voice_pack = VoicePack(data_dir / "piper", Path(settings.pip_voices_dir), self.tts.engine)
        self.voice_pack.on_change = self._voice_changed
        self.manager.subscribe(self._on_state_event)
        self.voice = VoicePipeline(self.manager, self.stt, self.planner, self.hub.publish)
        # away link (ADR-035): PIP dials this PC from other networks; only with the real board ("auto")
        self.away: AwayListener | None = None
        if transport == "config":
            if settings.pip_transport == "auto":
                self.away = AwayListener(self._away_config, self._away_relay)
            transport = make_transport(settings.pip_transport, settings.pip_sim_addr, settings.pip_serial_port,
                                       wifi_target=lambda: (settings.wifi_hosts(), settings.link_token()),
                                       away=self.away)
        self.link = DeviceLink(self.manager, transport if not isinstance(transport, str) else None, self.voice,
                               self.hub.publish)
        self.alarm_scheduler = AlarmScheduler(self.manager)
        self.alarm_audio = AlarmAudio(self, data_dir / "alarm_audio")
        self.manager.voice_for_style = self.alarm_voice
        self.apply_day_settings()
        self.weather = WeatherService(settings, self.manager)
        self.cost = CostMeter(self.db, settings)
        self.link.on_link_up = self._on_link_up
        self.link.on_diag = self._on_diag
        self.firmware = FirmwareUpdater(self.link, data_dir, paths.bundled_firmware())
        self.local_ai = LocalAI(settings.pip_local_ai_url, model=self.local_ai_model, on_usage=self.cost.record)
        self.apps = AppKeys(self.db)
        self.webhooks = Webhooks(self.db)
        self.lan = LanServer(data_dir)
        self.meetings = MeetingService(self.manager, data_dir, self.meeting_stt_model(), self._meeting_event,
                                       summarizer=self.planner, local_ai=self.local_ai,
                                       vault=self.vault,
                                       vocabulary=self.vocabulary, voice_busy=self._voice_busy,
                                       summary_quality=self.meeting_summary_quality, my_name=self.my_name,
                                       refine_task=self.refine_task_steps, cleanup=self.transcript_cleanup,
                                       voiceprints=speaker_embedder(self.settings.pip_speaker_model, data_dir / "models" / "speaker")
                                       if self.settings.pip_speaker_model in SPEAKER_MODELS else None,
                                       whisper_model=self.meeting_whisper_model,
                                       parakeet_dir=Path(settings.pip_parakeet_dir) if settings.pip_parakeet_dir else None,
                                       default_template=lambda: str(self.settings.prefs().get("summary_template") or "pip"),
                                       aliases=self.search_aliases,
                                       vectors=VectorIndex(self.db, self.local_ai, model=self.embed_model,
                                                           aliases=self.search_aliases,
                                                           enabled=self.search_vectors))
        self.stt.cleanup = self.transcript_cleanup()
        rec_dir = str(self.settings.prefs().get("recordings_dir") or "")
        if rec_dir:
            try:
                self.meetings.set_recordings_dir(Path(rec_dir))
            except OSError as e:  # unplugged drive, removed folder: record into the default folder until it's back
                log.warning("recordings folder %s unusable (%s); using %s", rec_dir, e, self.meetings.dir)
        self.pick_folder: Callable[[str], str | None] | None = None  # the desktop window's folder dialog (desktop.py)
        self.tts.ai_busy = self.meetings.ai_busy  # Kokoro steps aside while a local AI model works
        self.pc_recorder = PcRecorder(self.meetings, self.hub.publish)  # this PC's microphone + sound (ADR-043)
        self.streams = StreamRecorder(self.meetings, self.hub.publish)  # phones and apps over /ws/record
        self.voice.meetings = self.meetings
        self.stt.vocabulary = self.meetings.stt.vocabulary = self.vocabulary()
        self.nudges = NudgeScheduler(self.manager)
        self.notes = NoteStore(self.db)
        if settings.pip_tutorial:  # the Tutorial folder in Notes, written once (notes/tutorial.py)
            try:
                seed_tutorial(self.db, self.notes)
            except Exception:  # never stop the app over a help page
                log.exception("could not write the Tutorial folder")
        # voice notes from PIP (ADR-054): tidied by the local AI (prefs voice_note_ai local|off), never by Kimi
        self.voice_notes = VoiceNotes(self.notes, TagRepo(self.db), self.local_ai,
                                      mode=lambda: str(self.settings.prefs().get("voice_note_ai") or "local"),
                                      vocabulary=self.vocabulary, topics=self._note_topics)
        self.voice.note_hook = self.voice_notes.make
        # long notes on PIP's mic (ADR-054): to disk, no limit, started from the app or PIP's picker
        self.note_recorder = NoteRecorder(data_dir / "notes_audio", self.stt,
                                          lambda text, progress, source="pip", **kw: self.voice_notes.make(
                                              text, source, progress=progress, **kw),
                                          self.hub.publish, on_saved=self._note_saved, on_error=self._note_failed,
                                          append=self._dictated)
        self.voice.note_recorder = self.note_recorder
        self.note_images = data_dir / "note_images"  # pictures in notes (image blocks)
        self.library = Library(self.db)  # folders for notes, tasks and reminders, links, related items
        self.calendar = CalendarSync(self.db, settings, self.manager)
        self.manager.subscribe(self.calendar.on_change)
        self.chats = ChatStore(self.db, self.hub.publish)  # Ask PIP chats + day readouts (Recent)
        self.daily = DaySummary(self)  # the spoken day summary + action-item questions (daily/)
        self.daily.import_old_chats()
        self.voice.answer_waiting = lambda: self.daily.waiting
        self.voice.answer_hook = lambda text: self.daily.answer_text(text, source="pip")
        # PIP's agenda lists what the app's day lists do (ADR-057), and BOOT hold on its calendar reads the day
        self.link.agenda_sources = self._device_agenda
        self.link.on_read_day = self._read_day_from_pip
        self.voice.command_hook = self._voice_command
        # auto-update + error reports (ADR-056): updates only at a quiet moment, reports only on the user's click
        self.updates = Updater(data_dir, settings.prefs, settings.save_prefs, lambda: quiet_state_of(self),
                               settings.pip_update_url or DEFAULT_FEED, notify=self.hub.publish)
        self.problems = Problems(data_dir / "reports" / "problems.json", lambda: bool(settings.prefs().get("crash_reports")))
        self.reports = ErrorReports(data_dir, ISSUES_URL, self.problems)
        errors.on_report = self.problems.note
        self._ticker: asyncio.Task[None] | None = None
        self._calendar_task: asyncio.Task[None] | None = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self._model_cache: tuple[object, str] = (None, "")
        errors.setup_error_log(Path(settings.pip_db_path).parent / "logs" if settings.pip_db_path != ":memory:" else None)

    def kimi_model(self) -> str:
        """The configured model if the key offers it, else the newest preferred one (cached per key)."""
        s = self.settings
        key = s.api_key()
        if not key:
            raise PlannerError("no Kimi API key configured")
        wanted = str(s.prefs().get("kimi_model") or "")
        cache_key = (hash(key), wanted)
        if self._model_cache[0] != cache_key:
            with httpx.Client(timeout=15) as c:
                try:
                    model = resolve_model(c, s.moonshot_base_url, key, wanted)
                except httpx.HTTPError as e:
                    raise PlannerError(f"Kimi unreachable: {type(e).__name__}") from e
            self._model_cache = (cache_key, model)
        return self._model_cache[1]

    def planner(self) -> TaskPlanner:
        """Kimi planner that meters every call; raises BudgetExceeded once the monthly cap is spent."""
        s = self.settings
        self.cost.check_budget()
        p = make_planner(s.api_key(), s.moonshot_base_url, self.kimi_model(), s.pip_timezone, on_usage=self.cost.record)
        p.vocabulary = self.vocabulary()
        return p

    # ---- meetings: local AI summaries + Obsidian vault ----------------------------------------------
    def local_ai_model(self) -> str:
        return str(self.settings.prefs().get("local_ai_model") or LOCAL_AI_MODEL)

    def search_aliases(self) -> Aliases:
        """Alias groups for meeting search: the user's own (ADR-064, ADR-077)."""
        return Aliases.with_user(self.settings.prefs().get("search_aliases") or [])

    def embed_model(self) -> str:
        return str(self.settings.prefs().get("embed_model") or EMBED_MODEL)

    def search_vectors(self) -> bool:
        """Search meetings by meaning too, once the embedding model is downloaded (default on)."""
        return bool(self.settings.prefs().get("search_vectors", True))

    def transcript_cleanup(self) -> bool:
        """Drop "um"/"uh" and stutters from transcripts and voice commands (Settings; default on)."""
        return bool(self.settings.prefs().get("transcript_cleanup", True))

    def meeting_summary_quality(self) -> str:
        """"careful" (default: thinks, scans for commitments, checks them, writes up) or "fast" (one pass)."""
        q = str(self.settings.prefs().get("meeting_summary_quality") or "careful")
        return q if q in ("careful", "fast") else "careful"

    def my_name(self) -> str:
        """The user's name as a meeting speaker (Settings), else the remembered voice in most meetings."""
        name = str(self.settings.prefs().get("my_name") or "").strip()
        if name:
            return name
        from .meetings.actions import guess_my_name
        return guess_my_name(self.meetings.repo.all_with_summaries()) if hasattr(self, "meetings") else ""

    MEETING_STT_MODELS = ("auto", PARAKEET, "large-v3-turbo", "large-v3", "medium.en", "small.en")

    def meeting_stt_model(self) -> str:
        """Speech model for meetings. "auto": NVIDIA Parakeet-TDT-0.6B v3 on the CPU - the most accurate on far-field
        meeting audio (ADR-038/039/040; on the GPU an hour in ~1-2 min, on the CPU ~5-8 min)."""
        pick = str(self.settings.prefs().get("meeting_stt_model") or "auto")
        if pick != "auto" and pick in self.MEETING_STT_MODELS:
            return pick
        return PARAKEET

    def meeting_whisper_model(self) -> str:
        """Whisper for meetings when Parakeet can't run: large-v3-turbo on a working GPU, else the CPU model."""
        from .speech.stt import cuda_usable
        return "large-v3-turbo" if cuda_usable() else self.settings.pip_meeting_model

    def vault(self) -> ObsidianVault | None:
        p = self.settings.prefs()
        root = str(p.get("obsidian_vault") or "").strip()
        if not root or not Path(root).is_dir():
            return None
        return ObsidianVault(Path(root), str(p.get("obsidian_folder") or DEFAULT_FOLDER))

    def _voice_busy(self) -> bool:
        """A voice command is being heard or transcribed (Whisper on the GPU): summaries step aside. The overlay,
        not the open streams, decides: a capture cut off mid-way leaves a stream behind, while the stuck-state
        watchdog always clears the overlay."""
        return self.manager.overlay in ("LISTENING", "TRANSCRIBING")

    def _note_saved(self, note: dict[str, Any]) -> None:
        self.manager.set_ack(f"Note saved: {note.get('title', '')}")
        self.manager.changed()

    def _dictated(self, note_id: str, heard: str) -> dict[str, Any] | None:
        """Dictation into a page: the words, cleaned of fillers (no AI), added as a paragraph. None when the page is
        gone (the recorder then makes a note of its own) or nothing is left after cleaning (an empty paragraph)."""
        from .speech.cleanup import clean_text
        text = clean_text(heard, self.vocabulary()).strip() or heard.strip()
        return self.notes.append_block(note_id, "paragraph", text)

    def _note_failed(self, message: str, e: Exception) -> None:
        errors.report(self.db, "notes", "Voice note recording failed", message, e)

    def _note_topics(self) -> list[str]:
        """Meeting topics in use (meetings/graph.py), for voice-note tags (ADR-054)."""
        from .meetings.graph import topic_catalog
        repo = self.meetings.repo
        return topic_catalog(repo.all_with_summaries(), [p["name"] for p in repo.profiles()])

    def vocabulary(self) -> list[str]:
        v = self.settings.prefs().get("vocabulary") or []
        return [str(w) for w in v if str(w).strip()] if isinstance(v, list) else []

    def set_vocabulary(self, words: list[str]) -> list[str]:
        seen: dict[str, str] = {}
        for w in words:
            w = " ".join(str(w).split())[:40]
            if w and w.lower() not in seen:
                seen[w.lower()] = w
        out = list(seen.values())[:80]
        self.settings.save_prefs(vocabulary=out)
        self.stt.vocabulary = out
        self.meetings.stt.vocabulary = out
        return out

    # ---- device settings pushed over the link ------------------------------------------------
    WAKE_WORDS = {"hiesp": "Hi ESP", "jarvis": "Jarvis", "computer": "Computer", "hijoy": "Hi Joy"}

    def wake_settings(self) -> dict[str, Any]:
        p = self.settings.prefs()
        word = str(p.get("wake_word") or "hiesp")
        return {"enabled": bool(p.get("wake_enabled", True)), "word": word if word in self.WAKE_WORDS else "hiesp"}

    DAY_END_DEFAULT, DAY_START_DEFAULT = "21:00", "06:00"

    def day_settings(self) -> dict[str, Any]:
        """End of day on PIP: from `end` until `start` the next day, PIP shows only what's coming up."""
        p = self.settings.prefs()
        return {"enabled": bool(p.get("day_end_enabled", False)),
                "end": str(p.get("day_end") or self.DAY_END_DEFAULT),
                "start": str(p.get("day_start") or self.DAY_START_DEFAULT)}

    def apply_day_settings(self) -> None:
        d = self.day_settings()
        self.manager.day_window = day_window(d["end"], d["start"]) if d["enabled"] else ("", "")

    def away_settings(self) -> dict[str, Any]:
        """Away link: the public address PIP dials when it is not on the home network, and where we listen."""
        p = self.settings.prefs()
        try:
            listen = int(p.get("away_listen_port") or AWAY_PORT)
            port = int(p.get("away_port") or 0)
        except (TypeError, ValueError):
            listen, port = AWAY_PORT, 0
        host = str(p.get("away_host") or "")
        # tls: PIP wraps the link in TLS for TLS-routed tunnels (Tailscale Funnel --tls-terminated-tcp);
        # off for a plain router port forward straight to the listener
        mode = "relay" if p.get("away_mode") == "relay" else "listen"
        # relay mode (ADR-065): this PC dials the relay too; at home its LAN address, away the public name
        relay_hosts = [h for h in (p.get("away_relay_hosts") or []) if isinstance(h, str) and h] or ([host] if host else [])
        try:
            relay_port = int(p.get("away_relay_port") or 0) or port
        except (TypeError, ValueError):
            relay_port = port
        return {"enabled": bool(p.get("away_enabled")) and bool(host) and port > 0, "host": host, "port": port,
                "listen_port": listen, "tls": bool(p.get("away_tls", True)) and mode != "relay", "mode": mode,
                "relay_hosts": relay_hosts, "relay_port": relay_port,
                "relay_key_set": mode == "relay" and self.settings.relay_key() is not None}

    def _away_config(self) -> tuple[bool, int, bytes | None]:
        a = self.away_settings()
        return a["enabled"], a["listen_port"], self.settings.link_token()

    def _away_relay(self) -> tuple[list[str], int, bytes] | None:
        a = self.away_settings()
        key = self.settings.relay_key() if a["mode"] == "relay" else None
        if not (a["enabled"] and key and a["relay_hosts"] and a["relay_port"]):
            return None
        return a["relay_hosts"], a["relay_port"], key

    def device_config(self, include_token: bool) -> dict[str, Any]:
        away = self.away_settings()
        cfg: dict[str, Any] = {"wake": self.wake_settings(),
                               "remote": {"host": away["host"], "port": away["port"], "tls": away["tls"]}
                               if away["enabled"]
                               else {"host": ""}}
        if include_token:  # pairing only ever travels over the USB cable
            token = self.settings.link_token(create=True)
            if token:
                cfg["token"] = token.hex()
        return cfg

    def _device_agenda(self, start: Any, days: int) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
        """Synced calendar events + the user's undecided dated meeting items, for PIP's CALENDAR_SYNC."""
        from .meetings.actions import calendar_items
        events = self.calendar.events_for(start.isoformat(), days)
        return events, calendar_items(self.meetings.repo.all_with_summaries(), start, days, False)

    def _read_day_from_pip(self) -> None:
        """BOOT hold on PIP's calendar page: read the day summary on PIP, or stop it when it is being read."""
        if self.daily.running:
            self.daily.stop()
        else:
            self.daily.start_threadsafe(source="pip")

    def device_known(self) -> bool:
        """A PIP board was connected to this app at least once (USB, Wi-Fi, pairing) or is connected now. Until then the
        app hides everything about the board (telemetry, device settings, "hold KEY on PIP" hints)."""
        if self.link.linked:
            return True
        p = self.settings.prefs()
        return bool(p.get("device_seen") or p.get("device_net"))

    def _on_link_up(self, kind: str) -> None:
        if not self.settings.prefs().get("device_seen"):
            self.settings.save_prefs(device_seen=True)
        self.link.send_json(FrameType.DEVICE_CONFIG, self.device_config(include_token=kind == "USB_HARDWARE"))

    def _on_diag(self, diag: dict[str, Any]) -> None:
        wifi = diag.get("wifi") or {}
        if wifi.get("ip"):
            net = {"ip": wifi["ip"], "host": wifi.get("host", ""), "ssid": wifi.get("ssid", "")}
            if self.settings.prefs().get("device_net") != net:
                self.settings.save_prefs(device_net=net)

    def alarm_voice(self, style: str) -> str | None:
        """Piper voice for a spoken alarm: the user's choice in Settings, else the best installed one."""
        style = "male" if style == "male" else "female"
        installed = {p.stem for p in Path(self.settings.pip_voices_dir).glob("*.onnx")}
        pref = self.settings.prefs().get(f"alarm_voice_{style}")
        if str(pref or "").startswith("kokoro:") and self.tts.kokoro.ready:
            return str(pref)
        for name in [pref, *ALARM_VOICES[style]]:
            if name and name in installed:
                return str(name)
        return None

    def plan_task(self, text: str) -> Any:
        """Kimi breaks one chosen task into concrete steps (ActiveTask, incl. start_local). Raises PlannerError."""
        plan = self.planner().plan(text, activity="TASK")  # type: ignore[call-arg]
        if plan.active_task is None:
            raise PlannerError(plan.clarification_question or "Kimi did not return steps for this")
        return plan.active_task

    def plan_steps(self, text: str) -> tuple[str, str | None, list[dict[str, Any]]]:
        t = self.plan_task(text)
        return t.title, t.short_title, [s.model_dump() for s in t.steps]

    def refine_task_steps(self, tid: str, text: str) -> None:
        """Background: replace a new task's placeholder steps with Kimi's (if it is still untouched)."""
        if not self.settings.api_key():
            return

        def run() -> None:
            try:
                _, _, steps = self.plan_steps(text)
            except Exception as e:  # placeholder steps stay; the user can still edit them
                errors.report(self.db, "planner", "Step refinement failed", str(e), None, task=tid)
                return
            with self.manager.lock:
                if self.manager.device.state().get("active_task_id") == tid:
                    return  # already being worked on: don't pull the steps from under the user
                if self.manager.tasks.replace_open_steps(tid, steps):
                    self.manager.changed("task_refined", task_id=tid)

        threading.Thread(target=run, name="pip-refine", daemon=True).start()

    @property
    def planner_mode(self) -> str:
        return "KIMI" if self.settings.api_key() else "AI_NOT_CONFIGURED"

    async def start(self) -> None:
        self.loop = asyncio.get_running_loop()
        self.hub.bind(self.loop)
        await self.link.start()
        if self.away:
            self.away.start()
        self.meetings.recover()
        self.note_recorder.recover()  # note recordings the PC stopped in the middle of
        self.meetings.reopen_orphans()  # items whose reminder/task was deleted before this was tracked
        self.meetings.link_made_items()  # tasks made from meetings before they recorded their source and tags
        self.manager.drop_placeholder_steps()  # tasks whose own-name step sat beside real steps
        self.meetings.upgrade_voiceprints()  # once: old MFCC voiceprints -> the speaker model (ADR-038)
        if self.settings.pip_updates:
            self.updates.start()  # looks for a signed update now and then (ADR-056)
        self._ticker = asyncio.create_task(self._tick_alarms())
        self._calendar_task = asyncio.create_task(self._calendar_loop())
        self.weather.start()
        if self.settings.pip_stt_preload:
            self.stt.preload()

    # ---- voice output ------------------------------------------------------------------------
    def _voice_changed(self) -> None:
        """The optional voice was added or removed: use it from now on, and speak alarms made before it came."""
        self.tts.set_voice(self.settings.piper_voice())
        self.hub.publish("voice_updated", {})
        for a in self.manager.alarms.list() if self.tts.enabled else []:
            if a.get("enabled") and a.get("audio_mode") == "TTS":
                try:
                    self.alarm_audio.render(a)
                except Exception as e:  # rendered again when it rings
                    log.warning("could not prepare a spoken alarm: %s", e)

    def voice_wanted(self) -> bool:
        """Something here is meant to be spoken, but there is no voice: Pipsphere 1.4 shipped one, 1.5 does not."""
        return not self.tts.enabled and not self.tts.can_speak(self.tts.default_voice) and (
            bool(self.tts.voices()) or bool(self.settings.prefs().get("daily_summary_time"))
            or any(a.get("enabled") and a.get("audio_mode") == "TTS" for a in self.manager.alarms.list()))

    async def speak(self, text: str) -> bool:
        """Synthesize with Piper and play on PIP's speaker. Returns False if not possible."""
        if not self.tts.enabled or not self.link.linked:
            return False
        pcm = await asyncio.to_thread(self.tts.synthesize_pcm, text)
        return await speak_on_device(self.link, pcm)

    def _meeting_event(self, event: str, payload: dict[str, Any]) -> None:
        """Meeting changes go to the app (WebSocket) and to connected apps' webhooks."""
        self.hub.publish(event, payload)
        if event == "meeting_updated":
            self.webhooks.on_meeting(payload)

    def _on_state_event(self, kind: str, payload: dict[str, Any]) -> None:
        if not self.loop:
            return
        if kind == "alarm_triggered" and self.manager.ringing:
            aid = self.manager.ringing["id"]
            self.loop.call_soon_threadsafe(lambda: self._spawn(self.alarm_audio.ring_sequence(aid)))
        elif kind == "items_scheduled":
            ids, ack = list(payload.get("ids", [])), dict(payload.get("ack") or {})
            self.loop.call_soon_threadsafe(lambda: self._spawn(self._after_scheduled(ids, ack)))

    def _spawn(self, coro: Any) -> None:
        """Run a coroutine in the background and hold on to it: the loop keeps only a weak reference to a task, so
        an unreferenced one (an alarm's spoken ring, a nudge) may be garbage-collected before it finishes."""
        task = asyncio.ensure_future(coro)
        bg: set[asyncio.Future[Any]] = self.__dict__.setdefault("_bg_tasks", set())
        bg.add(task)
        task.add_done_callback(bg.discard)

    async def _nudge(self, texts: list[str]) -> None:
        """Nudges due together (three reminders at 9:00) are one chime and one spoken message, and wait for any
        speech already playing: PIP's speaker plays one stream at a time (voice_out.speech_turn)."""
        try:
            if not self.link.linked or not texts:
                return
            async with speech_turn(self.link):
                if not self.link.linked:
                    return
                self.link.play_chime(6)  # CONFIRM
                if self.tts.enabled:
                    pcm = await asyncio.to_thread(self.tts.synthesize_pcm, " ".join(texts))
                    await asyncio.sleep(0.7)  # let the chime finish first
                    await speak_on_device(self.link, pcm, hold_turn=False)
        except Exception as e:
            errors.report(self.db, "nudge", "Nudge failed", str(e), e)

    async def _after_scheduled(self, ids: list[str], ack: dict[str, str]) -> None:
        """Confirm out loud on PIP and pre-render any voice alarm so it plays instantly (even offline)."""
        try:
            if self.link.linked:
                self.link.play_chime(6)  # CONFIRM
                if ack.get("spoken") and self.tts.enabled:
                    await asyncio.sleep(0.7)
                    await self.speak(ack["spoken"])
            for aid in ids:
                a = self.manager.alarms.get(aid)
                if a and a.get("audio_mode") == "TTS":
                    await asyncio.to_thread(self.alarm_audio.render, a)
        except Exception as e:
            errors.report(self.db, "alarm", "Post-scheduling step failed", str(e), e)

    def _voice_command(self, text: str) -> bool:
        """A voice message that is a request to PIP itself rather than something to plan."""
        if daily_summary.wants_summary(text):
            self.daily.start_threadsafe(source="voice")
            return True
        return False

    async def stop(self) -> None:
        if self.daily.running:
            self.daily.stop()
        if self.pc_recorder.active:  # quitting PIP mid-meeting keeps what was recorded
            await asyncio.to_thread(self.pc_recorder.stop)
        self.lan.stop()
        self.weather.stop()
        if self._ticker:
            self._ticker.cancel()
        if self._calendar_task:
            self._calendar_task.cancel()
        if self.calendar._export_timer:
            self.calendar._export_timer.cancel()
        await self.link.stop()
        if self.away:
            self.away.stop()
        self.updates.stop()
        await asyncio.to_thread(self.tts.engine.close)
        if errors.on_report == self.problems.note:
            errors.on_report = None
        self.db.close()

    async def _calendar_loop(self) -> None:
        """Pull and push calendars while PIP is open. Not instant: phones update on the next pass."""
        while True:
            try:
                await asyncio.sleep(90)
                await asyncio.to_thread(self.calendar.sync_all)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.warning("calendar sync failed", exc_info=True)

    async def _tick_alarms(self) -> None:
        while True:
            try:
                self.alarm_scheduler.check()
                self.meetings.tick()
                self.daily.tick()  # the day summary at the time chosen in Settings
                fired = self.nudges.check()  # reminders due, tasks whose start time came: chime + say them
                if fired:
                    self._spawn(self._nudge(fired))
            except Exception:
                log.exception("alarm check failed")
            await asyncio.sleep(1.0)
