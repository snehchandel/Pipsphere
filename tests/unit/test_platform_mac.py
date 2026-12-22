"""Pipsphere on macOS (ADR-060): the Mac code paths, run on any OS by pretending to be a Mac where the code
reads sys.platform at call time. What only a real Mac can show (permissions, signing, the board's USB link,
speed) is listed in ADR-060."""
from __future__ import annotations

import ctypes
import os
import plistlib
import re
import socket
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from service import desktop
from service.capture import pc
from service.config import Settings
from service.main import create_app
from service.meetings import models
from service.reveal import reveal_command
from service.speech import light

ROOT = Path(__file__).resolve().parents[2]


# ---- the Mac's own sound: a loopback device (BlackHole & co.) ---------------------------------------------------
class FakeMic:  # TEST DOUBLE: a CoreAudio input as soundcard lists it
    def __init__(self, name: str) -> None:
        self.id, self.name = name.lower().replace(" ", "-"), name


class FakeSoundcard:  # TEST DOUBLE: soundcard's module API
    def __init__(self, names: list[str]) -> None:
        self.mics = [FakeMic(n) for n in names]

    def all_microphones(self) -> list[FakeMic]:
        return self.mics

    def default_microphone(self) -> FakeMic:
        return self.mics[0]

    def default_speaker(self) -> FakeMic:
        return FakeMic("MacBook Pro Speakers")

    def get_microphone(self, mid: str, include_loopback: bool = False) -> FakeMic:
        raise AssertionError("macOS has no soundcard loopback: never asked for")


@pytest.fixture
def mac(monkeypatch):  # type: ignore[no-untyped-def]
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(pc, "PC_SOUND_SUPPORTED", False)  # as on a Mac


def test_mac_records_its_own_sound_from_blackhole(mac, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    sc = FakeSoundcard(["MacBook Pro Microphone", "BlackHole 2ch"])
    monkeypatch.setattr(pc, "_sc", lambda: sc)
    src = pc.list_sources()
    assert src["pc_sound"]["available"] and src["pc_sound"]["name"] == "BlackHole 2ch"
    assert pc.pc_sound_available()
    assert pc._Source("pc", None)._open().name == "BlackHole 2ch"


def test_mac_without_a_loopback_device_records_microphones_only(mac, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(pc, "_sc", lambda: FakeSoundcard(["MacBook Pro Microphone", "USB Headset"]))
    assert pc.list_sources()["pc_sound"]["available"] is False
    assert not pc.pc_sound_available()
    with pytest.raises(RuntimeError, match="BlackHole"):
        pc._Source("pc", None)._open()


def test_loopback_lookup_is_mac_only(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(sys, "platform", "win32")
    assert pc.mac_loopback(FakeSoundcard(["BlackHole 2ch"])) is None


# ---- Apple silicon: Ollama on Metal with unified memory ----------------------------------------------------------
@pytest.mark.parametrize(("ram", "share"), [(16.0, 10.6), (64.0, 48.0)])
def test_apple_silicon_gpu_is_the_metal_share_of_ram(monkeypatch, ram, share) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(models.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(models, "_apple_chip", lambda: "Apple M3 Pro")
    monkeypatch.setattr(models, "_ram_gb", lambda: ram)
    monkeypatch.setattr(models, "_nvidia", lambda: pytest.fail("no nvidia-smi on a Mac"))
    monkeypatch.setattr(models, "_HW", None)
    hw = models.hardware()
    assert hw == {"gpu": "Apple M3 Pro GPU", "vram_gb": share, "ram_gb": ram, "unified": True}


def test_unified_memory_fit_never_counts_ram_twice() -> None:
    m16 = {"gpu": "Apple M2 GPU", "vram_gb": 10.6, "ram_gb": 16.0, "unified": True}
    assert models.fit(3.3, m16) == "gpu"         # an e4b-sized model runs on Metal
    assert models.fit(9.3, m16) == "too_big"     # GPU share + "spare RAM" would wrongly add up to 21 GB
    m32 = {"gpu": "Apple M2 GPU", "vram_gb": 21.1, "ram_gb": 32.0, "unified": True}
    assert models.fit(20.0, m32) == "mixed"


def test_the_nvidia_speech_pack_card_stays_hidden_on_a_mac(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(models, "_HW", {"gpu": "Apple M2 GPU", "vram_gb": 10.6, "ram_gb": 16.0, "unified": True})
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False, pip_stt_preload=False,
                 pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"))
    with TestClient(create_app(s)) as c:
        assert c.get("/api/v1/settings/gpu-pack").json()["gpu"] == ""
        listing = c.get("/api/v1/settings/local-ai/models").json()
        assert listing["hardware"]["unified"] is True


# ---- speech yields to the local AI: macOS QoS instead of thread priority ----------------------------------------
class FakeLibSystem:  # TEST DOUBLE: the three libSystem calls mac_utility_qos makes
    def __init__(self) -> None:
        self.calls: list[tuple[int, int]] = []
        self.pthread_self = _Callable(lambda: 1234)
        self.pthread_get_qos_class_np = _Callable(self._get)
        self.pthread_set_qos_class_self_np = _Callable(lambda c, r: self.calls.append((c, r)) or 0)

    @staticmethod
    def _get(thread: Any, qos: Any, rel: Any) -> int:
        qos._obj.value, rel._obj.value = 0x19, 0  # user-initiated
        return 0


class _Callable:
    def __init__(self, fn: Any) -> None:
        self.fn, self.restype, self.argtypes = fn, None, None

    def __call__(self, *a: Any) -> Any:
        return self.fn(*a)


def test_mac_speech_runs_as_utility_then_gets_its_class_back(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    lib = FakeLibSystem()
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(light, "_libsystem", lambda: lib)
    with light.low_priority():
        assert lib.calls == [(light.QOS_CLASS_UTILITY, 0)]
    assert lib.calls[-1] == (0x19, 0)
    assert lib.pthread_self.restype is ctypes.c_void_p  # a 64-bit pointer, never cut to an int


def test_no_libsystem_runs_speech_unchanged(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    def missing() -> Any:
        raise OSError("no libSystem")

    monkeypatch.setattr(light, "_libsystem", missing)
    with light.mac_utility_qos():
        pass


# ---- Finder / Explorer -------------------------------------------------------------------------------------------
def test_reveal_uses_each_systems_file_manager(tmp_path) -> None:  # type: ignore[no-untyped-def]
    f = tmp_path / "m1.wav"
    assert reveal_command(f, True, "darwin") == ["open", "-R", str(f)]
    assert reveal_command(tmp_path, False, "darwin") == ["open", str(tmp_path)]
    assert reveal_command(f, True, "win32") == ["explorer", "/select,", str(f)]
    assert reveal_command(tmp_path, False, "win32") is None  # os.startfile
    assert reveal_command(f, True, "linux") == ["xdg-open", str(tmp_path)]


# ---- login item --------------------------------------------------------------------------------------------------
def test_login_item_starts_the_app_bundle_through_launch_services() -> None:
    exe = "/Applications/Pipsphere.app/Contents/MacOS/Pipsphere"
    assert desktop.mac_login_arguments([exe, "--background"]) == \
        ["/usr/bin/open", "-g", "-a", "/Applications/Pipsphere.app", "--args", "--background"]
    plist = plistlib.loads(plistlib.dumps(desktop.mac_launch_agent(["/usr/bin/open"])))
    assert plist["RunAtLoad"] and plist["LimitLoadToSessionType"] == "Aqua" and plist["Label"] == "com.pip.companion"


@pytest.mark.parametrize("where", ["/private/var/folders/x/T/AppTranslocation/ABC/d/Pipsphere.app",
                                   "/Volumes/Pipsphere 1.4.0/Pipsphere.app"])
def test_login_item_refuses_a_translocated_or_mounted_copy(where) -> None:  # type: ignore[no-untyped-def]
    assert desktop.mac_login_arguments([f"{where}/Contents/MacOS/Pipsphere", "--background"]) is None


def test_login_item_from_the_repository_runs_python() -> None:
    cmd = ["/repo/.venv/bin/python", "/repo/tools/pip_tray.pyw", "--background"]
    assert desktop.mac_login_arguments(cmd) == cmd


# ---- one PIP per user (Unix socket): POSIX only, so it runs in the macOS CI job ---------------------------------
@pytest.mark.skipif(not hasattr(socket, "AF_UNIX") or os.name == "nt", reason="Unix sockets + fcntl (macOS/Linux)")
def test_posix_second_start_shows_the_running_pip(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(desktop, "_PORT", f"t{os.getpid()}")
    monkeypatch.setattr(desktop, "ACK_WAIT_S", 1.5)
    short = tempfile.mkdtemp(prefix="pip-", dir="/tmp")  # a socket path holds ~100 characters; tmp_path is longer on a Mac
    monkeypatch.setattr("tempfile.gettempdir", lambda: short)
    first = desktop.PosixInstance()
    assert first.first
    shown: list[int] = []
    first.watch_show(lambda: shown.append(1) is None)
    second = desktop.PosixInstance()
    assert not second.first and second.open_or_show(timeout_s=3) is False and shown == [1]
    first.release()
    third = desktop.PosixInstance()  # the first quit: a new start is THE PIP
    assert third.first
    third.release()


# ---- the board on a Mac: pyserial lists /dev/cu.* call-out ports; the VID/PID check stays the same ------------
def test_board_is_found_on_a_mac_usb_port(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from service.transport import usb_serial

    ports = [SimpleNamespace(device="/dev/cu.Bluetooth-Incoming-Port", vid=None, pid=None),
             SimpleNamespace(device="/dev/cu.usbserial-0001", vid=0x10C4, pid=0xEA60),  # some other USB serial
             SimpleNamespace(device="/dev/cu.usbmodem1101", vid=0x303A, pid=0x1001)]
    monkeypatch.delenv("PIP_SERIAL_PORT", raising=False)
    monkeypatch.setattr(usb_serial.list_ports, "comports", lambda: ports)
    assert usb_serial.find_board_port() == "/dev/cu.usbmodem1101"


# ---- packaging: the .dmg the updater expects, signing, CI ---------------------------------------------------------
def test_mac_build_makes_the_dmg_the_update_manifest_names() -> None:
    from service.updates.manifest import ASSET_NAMES

    script = (ROOT / "tools" / "build_mac.sh").read_text(encoding="utf-8")
    assert "\r" not in script  # bash on the Mac: LF only
    assert ASSET_NAMES["macos"] == ("Pipsphere-{version}.dmg", "PIP-{version}.dmg")
    assert 'DMG="$ROOT/build/app/Pipsphere-$VERSION.dmg"' in script
    for step in ("--options runtime", "--entitlements", "notarytool submit", "stapler staple", "--release"):
        assert step in script, step


def test_entitlements_allow_the_microphone_under_the_hardened_runtime() -> None:
    ent = plistlib.loads((ROOT / "tools" / "macos" / "entitlements.plist").read_bytes())
    assert ent["com.apple.security.device.audio-input"] is True
    assert "com.apple.security.app-sandbox" not in ent  # PIP opens the board's serial port and serves a local API


def test_ci_workflow_is_manual_only_and_holds_no_secrets() -> None:
    yaml = pytest.importorskip("yaml")
    text = (ROOT / ".github" / "workflows" / "build.yml").read_text(encoding="utf-8")
    wf = yaml.safe_load(text)
    triggers = wf.get("on", wf.get(True))  # YAML 1.1 reads a bare `on` key as True
    assert set(triggers) == {"workflow_dispatch"}
    assert {job["runs-on"] for job in wf["jobs"].values() if isinstance(job["runs-on"], str)} >= {"macos-15"}
    assert not re.search(r"-----BEGIN|AKIA[0-9A-Z]{16}", text)
