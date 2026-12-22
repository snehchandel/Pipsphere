"""Smoke test of the packaged app (ADR-034): starts the built Pipsphere.exe on a spare port with a throw-away data folder
and checks that it really runs on its own - service, companion UI, the separate voice program, Whisper, bundled firmware, the
single-instance guard - and that no test doubles or CUDA DLLs were bundled.

  python tools/smoke_exe.py build/app/dist/Pipsphere/Pipsphere.exe [--skip-stt] [--gpu]
  python tools/smoke_exe.py build/app/dist/Pipsphere.app/Contents/MacOS/Pipsphere [--skip-stt]      (macOS)
Run by tools/build_exe.ps1 / tools/build_mac.sh after every build. Never touches the real data folder, keyring or the board.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))
PORT = 18431
URL = f"http://127.0.0.1:{PORT}"


def check(ok: bool, what: str) -> None:
    print(("  ok   " if ok else "  FAIL ") + what, flush=True)
    if not ok:
        raise SystemExit(1)


def wait(pred, timeout: float, step: float = 0.5) -> bool:  # type: ignore[no-untyped-def]
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            if pred():
                return True
        except httpx.HTTPError:
            pass
        time.sleep(step)
    return False


def internal_dir(exe: Path) -> Path:
    """The bundle folder (sys._MEIPASS): _internal/ next to Pipsphere.exe, Contents/Frameworks in Pipsphere.app."""
    return exe.parent.parent / "Frameworks" if exe.parent.name == "MacOS" else exe.parent / "_internal"


def app_root(exe: Path) -> Path:
    return exe.parents[2] if exe.parent.name == "MacOS" else exe.parent


def bundle_checks(exe: Path) -> None:
    internal = internal_dir(exe)
    names = {p.name.lower() for p in app_root(exe).rglob("*")}
    check(not any(n.startswith(("fake_kimi", "fake_ollama")) for n in names), "no test doubles bundled")
    check(not (internal / "nvidia").exists() and "cublas64_12.dll" not in names, "CUDA DLLs not bundled (GPU add-on)")
    check((internal / "ui" / "index.html").exists(), "companion UI bundled")
    gpl = [n for n in names if n.startswith(("piper", "espeak", "phonemize"))]
    check(not gpl, f"no GPL voice engine bundled (ADR-080){': ' + ', '.join(gpl[:3]) if gpl else ''}")
    check(any((internal / "service" / "storage" / "migrations").glob("*.sql")), "migrations bundled")
    size = sum(p.stat().st_size for p in app_root(exe).rglob("*") if p.is_file() and not p.is_symlink()) / 1e6
    print(f"       app folder: {size:.0f} MB")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("exe", type=Path)
    ap.add_argument("--skip-stt", action="store_true", help="do not load Whisper (copies ~0.5 GB into the temp folder)")
    ap.add_argument("--gpu", action="store_true",
                    help="fill the GPU speech pack from this venv's NVIDIA wheels (~2 GB copy) and expect Whisper on CUDA")
    ap.add_argument("--download-voice", action="store_true",
                    help="press Add a voice for real, ~100 MB (always done where no local voice exists, e.g. on CI)")
    a = ap.parse_args()
    exe = a.exe.resolve()
    check(exe.exists(), f"{exe} exists")
    bundle_checks(exe)

    data = Path(tempfile.mkdtemp(prefix="pip-smoke-"))
    voices = [] if a.download_voice else sorted((ROOT / "data" / "voices").glob("*.onnx"))
    env = dict(os.environ, PIP_DATA_DIR=str(data), PIP_HOST_PORT=str(PORT), PIP_TRANSPORT="none",
               PIP_USE_KEYRING="false", PIP_WEATHER="false", PIP_STT_PRELOAD=str(not a.skip_stt).lower(),
               PIP_LOCAL_AI_URL="http://127.0.0.1:9")
    if voices:  # the optional voice (speech/voice_pack.py): this venv's Piper and voice, laid out as the download is
        import piper  # type: ignore[import-not-found]

        shutil.copytree(Path(piper.__file__).parent, data / "piper" / "piper", ignore=shutil.ignore_patterns("__pycache__"))
        (data / "voices").mkdir(parents=True)
        for f in (voices[0], voices[0].with_suffix(".onnx.json")):
            if f.exists():
                shutil.copy2(f, data / "voices" / f.name)
        env["PIP_PIPER_VOICE"] = str(data / "voices" / voices[0].name)
    if a.gpu:  # what speech/gpu_pack.py would download, copied from the development venv instead
        import nvidia  # type: ignore[import-not-found]
        from service.speech.gpu_pack import MARKER, WHEELS

        base = Path(next(iter(nvidia.__path__)))
        for w in WHEELS:
            shutil.copytree(base / w.part / "bin", data / "gpu" / w.part / "bin")
        (data / "gpu" / MARKER).write_text("{}", encoding="utf-8")
    proc = subprocess.Popen([str(exe), "--background"], env=env)
    try:
        check(wait(lambda: httpx.get(URL + "/api/v1/health", timeout=2).status_code == 200, 120),
              "service answers /health")
        r = httpx.get(URL + "/", timeout=5)
        check(r.status_code == 200 and "<div id=\"root\"" in r.text, "companion UI served")
        check(httpx.get(URL + "/settings", timeout=5).status_code == 200, "client-side route served")
        s = httpx.get(URL + "/api/v1/settings", timeout=5).json()
        check("stt" in s and "tts" in s, f"settings API (tts: {s.get('tts')})")
        if not voices:  # what a new user does: the real download, then the separate voice program (ADR-080)
            pack = URL + "/api/v1/settings/voice-pack"
            check(httpx.get(pack, timeout=5).json()["ready"] is False, "no voice on a fresh install")
            httpx.post(pack, timeout=20)
            check(wait(lambda: httpx.get(pack, timeout=5).json()["state"] in ("done", "error"), 240), "voice download ends")
            v = httpx.get(pack, timeout=5).json()
            check(bool(v["ready"]), f"voice downloaded and checked ({v['state']} {v['error']})")
        if voices or v["ready"]:
            w = httpx.get(URL + "/api/v1/speech/say.wav", params={"text": "Pipsphere is packaged."}, timeout=60)
            check(w.status_code == 200 and w.content[:4] == b"RIFF" and len(w.content) > 20_000,
                  f"Piper speaks ({len(w.content) // 1000} KB WAV)")
        fw = httpx.get(URL + "/api/v1/firmware", timeout=5)
        bundled = (internal_dir(exe) / "firmware" / "pip_firmware.bin").exists()
        check(fw.status_code == 200 and (bool(fw.json()["available"]) or not bundled),
              f"firmware updater offers the bundled image ({str(fw.json()['available'])[:90]})")
        ph = httpx.get(URL + "/phone/", timeout=5)
        check(ph.status_code == 200 and "Pipsphere on your phone" in ph.text, "phone page served (ADR-043)")
        mcp = httpx.post(URL + "/mcp", timeout=10, headers={"accept": "application/json, text/event-stream"},
                         json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        tools = {t["name"] for t in mcp.json().get("result", {}).get("tools", [])} if mcp.status_code == 200 else set()
        check("list_meetings" in tools and "start_recording" in tools, f"MCP server answers ({len(tools)} tools, ADR-042)")
        src = httpx.get(URL + "/api/v1/recording/sources", timeout=15)
        check(src.status_code == 200 and "microphones" in src.json(),
              f"recording sources ({len(src.json().get('microphones', []))} microphones, soundcard bundled)")
        tpl = httpx.get(URL + "/api/v1/meetings/templates", timeout=5)
        check(tpl.status_code == 200 and len(tpl.json()["templates"]) >= 8, "summary formats")
        g = httpx.get(URL + "/api/v1/settings/gpu-pack", timeout=15)
        check(g.status_code == 200 and not g.json()["from_python_env"], f"GPU add-on status ({g.json()['state']})")
        if not a.skip_stt:
            check(wait(lambda: httpx.get(URL + "/api/v1/settings", timeout=5).json()["stt_ready"], 300, 2),
                  f"Whisper loads ({httpx.get(URL + '/api/v1/settings', timeout=5).json()['stt']})")
            check(any((data / "models").glob("models--*")), "Whisper model kept in PIP's data folder")
            if a.gpu:
                stt = httpx.get(URL + "/api/v1/settings", timeout=5).json()["stt"]
                check("cuda" in stt, f"Whisper runs on the GPU with the add-on ({stt})")
        second = subprocess.run([str(exe), "--background"], check=False, env=env, timeout=30)
        check(second.returncode == 0 and proc.poll() is None, "second start hands over to the running app")
        check((data / "pip.db").exists() and (data / "logs" / "pip.log").exists(), "data + logs in the data folder")
        check(proc.poll() is None, "still running")
    finally:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/pid", str(proc.pid), "/t", "/f"], capture_output=True, check=False)
        else:
            proc.kill()
        proc.wait(10)
        shutil.rmtree(data, ignore_errors=True)
    print("smoke test passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
