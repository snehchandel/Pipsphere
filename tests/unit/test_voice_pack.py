"""The optional voice (ADR-080): downloaded on request, checked, run as its own program; never part of Pipsphere."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from service.config import Settings
from service.main import create_app
from service.speech import piper_engine
from service.speech.piper_engine import PiperEngine, one_line
from service.speech.tts import TextToSpeech
from service.speech.voice_pack import ENGINES, VOICE, VOICE_FILES, File, VoicePack

from tests.support.fake_piper import wheel

ROOT = Path(__file__).parents[2]
FILES = {".onnx": b"voice model", ".onnx.json": b"{}"}


@pytest.fixture(autouse=True)
def no_dev_piper(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """As in the packaged app: only the downloaded engine counts, not the venv's own piper."""
    real = piper_engine.importlib.util.find_spec
    monkeypatch.setattr(piper_engine.importlib.util, "find_spec", lambda n, *a: None if n == "piper" else real(n, *a))


def _file(b: bytes) -> File:
    return File(hashlib.sha256(b).hexdigest(), len(b))


def _client(served: dict[str, bytes], asked: list[str]) -> httpx.Client:
    def handler(r: httpx.Request) -> httpx.Response:
        name = r.url.path.rsplit("/", 1)[-1]
        asked.append(name)
        if name == "json":
            return httpx.Response(200, json={"urls": [{"url": "https://files.test/piper.whl",
                                                       "digests": {"sha256": _file(wheel()).sha256}}]})
        return httpx.Response(200, content=served[name])
    return httpx.Client(transport=httpx.MockTransport(handler))


def _pack(tmp: Path, engine: PiperEngine | None = None, **served: bytes) -> tuple[VoicePack, list[str]]:
    files = {"piper.whl": wheel(), VOICE + ".onnx": FILES[".onnx"], VOICE + ".onnx.json": FILES[".onnx.json"]}
    asked: list[str] = []
    pack = VoicePack(tmp / "piper", tmp / "voices", engine or PiperEngine(tmp / "piper"), "https://pypi.test/pypi",
                     client=lambda: _client({**files, **{k.replace("_", "."): v for k, v in served.items()}}, asked),
                     engine_file=_file(wheel()), voice_url=f"https://voices.test/{VOICE}",
                     voice_files={k: _file(v) for k, v in FILES.items()})
    return pack, asked


def test_download_then_speak_in_a_process_of_its_own_then_remove(tmp_path) -> None:  # type: ignore[no-untyped-def]
    engine = PiperEngine(tmp_path / "piper")
    tts = TextToSpeech("", tmp_path / "voices", engine=engine)
    pack, _ = _pack(tmp_path, engine)
    pack.on_change = lambda: tts.set_voice("")
    assert not tts.enabled and "no voice" in tts.status and not pack.installed()
    with pytest.raises(RuntimeError, match="Settings"):
        tts.synthesize_pcm("hello")
    pack.start()
    pack.wait(20)
    assert pack.state == "done" and pack.installed() and tts.enabled, pack.error
    assert (tmp_path / "piper" / "piper_tts-1.8.0.dist-info" / "licenses" / "COPYING").exists()  # its licence stays with it
    assert not (tmp_path / "piper" / "_download").exists()
    try:
        assert abs(tts.synthesize_pcm("one two three").size - 4800) < 5  # 0.3 s at 16 kHz
        assert abs(tts.synthesize_pcm("one two three", length_scale=2.0).size - 9600) < 5
        first = next(iter(engine._open.values())).proc
        assert first.poll() is None and first.args[:3] != [] and "--piper" in first.args  # really another process
        assert tts.synthesize_pcm("... !").size == 0
        with pytest.raises(RuntimeError, match="bad voice file"):
            tts.synthesize_pcm("crash.")
        assert "error" in tts.status
        assert tts.synthesize_pcm("again").size > 0 and "error" not in tts.status  # a new process takes over
    finally:
        pack.remove()  # also closes the program: Windows would keep its files locked
    assert not engine._open and first.poll() is not None
    assert not tts.enabled and not (tmp_path / "piper").exists() and not list((tmp_path / "voices").iterdir())


def test_a_voice_from_1_4_is_kept_and_only_the_engine_fetched(tmp_path) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / "voices").mkdir()
    (tmp_path / "voices" / "mine.onnx").write_bytes(b"x")
    pack, asked = _pack(tmp_path)
    assert pack.total_bytes == len(wheel())
    pack.start()
    pack.wait(20)
    assert pack.installed() and not any(VOICE in a for a in asked)
    pack.remove()
    assert (tmp_path / "voices" / "mine.onnx").exists()


def test_a_corrupt_file_installs_nothing(tmp_path) -> None:  # type: ignore[no-untyped-def]
    pack, _ = _pack(tmp_path, piper_whl=wheel()[:-4] + b"evil")
    pack.start()
    pack.wait(20)
    assert pack.state == "error" and "checksum" in pack.error
    assert not pack.installed() and not (tmp_path / "piper" / "piper").exists()


def test_one_line_keeps_pauses() -> None:
    assert one_line("Good morning\n\nTime to get up.\n Coffee first") == "Good morning. Time to get up. Coffee first"


def test_routes_and_wanted(tmp_path) -> None:  # type: ignore[no-untyped-def]
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False, pip_stt_preload=False,
                 pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"), pip_voices_dir=str(tmp_path / "voices"))
    with TestClient(create_app(s)) as c:
        svc = c.app.state.services  # type: ignore[attr-defined]
        v = c.get("/api/v1/setup").json()["voice"]
        assert v["ready"] is False and v["wanted"] is False and v["total_mb"] > 60
        for r in (c.get("/api/v1/speech/say.wav", params={"text": "hi"}), c.post("/api/v1/speech/say", json={"text": "hi"}),
                  c.post("/api/v1/daily-summary/start", json={})):
            assert r.status_code == 409 and "Settings" in r.json()["detail"], r.text
        a = c.post("/api/v1/alarms", json={"title": "Wake up", "local_hhmm": "07:00", "schedule_kind": "RECURRING",
                                           "rrule_days": "MON", "audio_mode": "TTS", "tts_script": "Good morning."})
        assert a.status_code < 300, a.text
        assert c.get("/api/v1/settings/voice-pack").json()["wanted"] is True  # a spoken alarm without a voice
        pack, _ = _pack(tmp_path, svc.tts.engine)
        pack.on_change = svc._voice_changed
        svc.voice_pack = pack
        assert c.post("/api/v1/settings/voice-pack").status_code == 200
        pack.wait(20)
        v = c.get("/api/v1/settings/voice-pack").json()
        assert v["ready"] and v["state"] == "done" and not v["wanted"], v
        assert list((tmp_path / "alarm_audio").glob("*.pcm"))  # the alarm made before is spoken from now on
        assert c.post("/api/v1/settings/voice-pack").status_code == 409
        assert c.get("/api/v1/speech/say.wav", params={"text": "hi there"}).content[:4] == b"RIFF"
        assert c.delete("/api/v1/settings/voice-pack").json()["ready"] is False


def test_never_bundled_and_every_download_pinned() -> None:
    runtime = (ROOT / "host" / "requirements-runtime.txt").read_text(encoding="utf-8")
    assert not re.search(r"^piper", runtime, re.MULTILINE)
    spec = (ROOT / "tools" / "pip.spec").read_text(encoding="utf-8")
    assert '"piper",' in spec.split("excludes = [", 1)[1].split("]", 1)[0]
    for f in (ROOT / "host" / "service").rglob("*.py"):
        assert not re.search(r"^\s*(import piper\b|from piper\b)", f.read_text(encoding="utf-8"), re.MULTILINE), f
    for d in (*ENGINES.values(), *VOICE_FILES.values()):
        assert re.fullmatch(r"[0-9a-f]{64}", d.sha256) and d.size
