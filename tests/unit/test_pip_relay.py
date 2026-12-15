"""PIP relay (ADR-065): the PC parks a connection at the relay, PIP dials the relay, the relay joins them and the
away-link handshake + sealed records run end to end through it."""
from __future__ import annotations

import asyncio
import importlib.util
import socket
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from service.protocol import FrameType, encode
from service.transport import AutoTransport, AwayListener

from tests.unit.test_away_link import HB, TOKEN, FakeAwayPip, _free_port, _wait

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("pip_relay", ROOT / "tools" / "pip_relay.py")
assert _spec and _spec.loader
pip_relay = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pip_relay)

RELAY_KEY = bytes(range(100, 132))


class RelayThread:
    def __init__(self, key: bytes = RELAY_KEY) -> None:
        self.port = _free_port()
        self.relay = pip_relay.Relay(key)
        self.loop = asyncio.new_event_loop()
        self._srv: Any = None
        ready = threading.Event()

        def run() -> None:
            asyncio.set_event_loop(self.loop)
            self._srv = self.loop.run_until_complete(
                asyncio.start_server(self.relay.handle, "127.0.0.1", self.port))
            ready.set()
            self.loop.run_forever()

        self.t = threading.Thread(target=run, daemon=True)
        self.t.start()
        assert ready.wait(3)

    def stop(self) -> None:
        async def _shut() -> None:
            self._srv.close()
            me = asyncio.current_task()
            tasks = [t for t in asyncio.all_tasks() if t is not me]
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self.loop.stop()
        asyncio.run_coroutine_threadsafe(_shut(), self.loop)
        self.t.join(3)


@pytest.fixture
def relay():  # type: ignore[no-untyped-def]
    r = RelayThread()
    yield r
    r.stop()


def _listener(relay_port: int, key: bytes = RELAY_KEY, hosts: list[str] | None = None) -> AwayListener:
    lst = AwayListener(lambda: (True, 18423, TOKEN), lambda: (hosts or ["127.0.0.1"], relay_port, key))
    lst.start()
    return lst


def test_pip_and_pc_meet_at_the_relay(relay, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr("service.transport.auto.find_board_port", lambda: None)
    lst = _listener(relay.port)
    got: list[int] = []
    t = AutoTransport(None, lambda: ([], TOKEN), on_frame=lambda f: got.append(f.type), away=lst)
    try:
        assert _wait(lambda: relay.relay.stats["pc_parked"] == 1)
        st = lst.status()
        assert st["mode"] == "relay" and st["relay_connected"] and not st["listening"]
        pip = FakeAwayPip(relay.port)  # PIP dials the relay, not the PC
        t.start()
        assert _wait(lambda: FrameType.HEARTBEAT in got)
        assert pip.pc_ok is True and t.kind == "WIFI_AWAY"
        t.send(FrameType.UI_UPDATE, b'{"x":"' + b"y" * 4000 + b'"}')
        assert _wait(lambda: pip.got == [FrameType.UI_UPDATE])
        pip.send_sealed(encode(FrameType.HEARTBEAT, HB, 3, 0))
        assert _wait(lambda: got.count(FrameType.HEARTBEAT) == 2)
        assert relay.relay.stats["pip_joined"] == 1
        assert lst.status()["last_peer"] == "relay 127.0.0.1"

        # the PC parked a fresh connection at once, so PIP's redial joins again and the transport moves over
        assert _wait(lambda: relay.relay.stats["pc_parked"] == 2)
        pip2 = FakeAwayPip(relay.port)
        assert _wait(lambda: pip2.pc_ok is True)
        assert _wait(lambda: pip.closed.is_set())
        t.send(FrameType.DIAG_REPORT)
        assert _wait(lambda: pip2.got == [FrameType.DIAG_REPORT])
        assert t.disconnects == 0
    finally:
        t.stop()
        lst.stop()


def test_wrong_relay_key_never_parks(relay) -> None:  # type: ignore[no-untyped-def]
    lst = _listener(relay.port, key=b"\x11" * 32)
    try:
        assert _wait(lambda: relay.relay.stats["pc_rejected"] >= 1)
        assert relay.relay.stats["pc_parked"] == 0
        assert _wait(lambda: "relay key" in lst.status()["error"])
        pip = FakeAwayPip(relay.port)  # nobody to join: the relay hangs up on PIP
        assert _wait(lambda: pip.closed.is_set() or pip.pc_ok is False)
        assert relay.relay.stats["pip_no_pc"] == 1
    finally:
        lst.stop()


def test_wrong_link_token_fails_end_to_end(relay) -> None:  # type: ignore[no-untyped-def]
    lst = _listener(relay.port)
    try:
        assert _wait(lambda: relay.relay.stats["pc_parked"] == 1)
        pip = FakeAwayPip(relay.port, token=b"\xee" * 32)  # an impostor PIP: the PC's proof does not match
        assert _wait(lambda: pip.pc_ok is not None)
        assert pip.pc_ok is False
        pip.close()
        assert _wait(lambda: lst.status()["rejected"] == 1)
        assert not lst.waiting()
    finally:
        lst.stop()


def test_relay_hosts_are_tried_in_order(relay) -> None:  # type: ignore[no-untyped-def]
    dead = _free_port()  # nothing listens here (a public name unreachable from home, say)
    lst = AwayListener(lambda: (True, 18423, TOKEN), lambda: (["127.0.0.1"], dead, RELAY_KEY))
    lst.start()
    try:
        assert _wait(lambda: "cannot reach the relay" in lst.status()["error"])
    finally:
        lst.stop()
    lst = _listener(relay.port, hosts=["no-such-relay.invalid", "127.0.0.1"])
    try:
        assert _wait(lambda: relay.relay.stats["pc_parked"] == 1, 8)
        assert lst.status()["relay_host"] == f"127.0.0.1:{relay.port}"
    finally:
        lst.stop()


def test_strangers_are_hung_up_on(relay) -> None:  # type: ignore[no-untyped-def]
    s = socket.create_connection(("127.0.0.1", relay.port), timeout=3)
    s.sendall(b"GET / HTTP/1.1\r\n\r\n")
    assert s.recv(64) == b""
    s.close()
    s = socket.create_connection(("127.0.0.1", relay.port), timeout=3)
    s.sendall(pip_relay.MAGIC)
    s.recv(16)
    s.sendall(b"\0" * 32)  # cannot answer the nonce without the key
    assert s.recv(64) == b""
    s.close()
    assert relay.relay.stats["pc_rejected"] == 1 and relay.relay.stats["pc_parked"] == 0


def test_repeated_wrong_keys_are_banned(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    r = pip_relay.Relay(RELAY_KEY)
    r.fails["203.0.113.9"] = [time.monotonic()] * pip_relay.BAN_FAILS
    assert r._banned("203.0.113.9") and not r._banned("203.0.113.10")
    r.fails["203.0.113.9"] = [time.monotonic() - pip_relay.BAN_S - 1] * pip_relay.BAN_FAILS
    assert not r._banned("203.0.113.9")


def test_relay_key_file(tmp_path) -> None:  # type: ignore[no-untyped-def]
    f = tmp_path / "key"
    f.write_text(RELAY_KEY.hex() + "\n")
    assert pip_relay.load_key(str(f)) == RELAY_KEY
    f.write_text("abcd")
    with pytest.raises(SystemExit):
        pip_relay.load_key(str(f))


def test_relay_mode_settings_and_api(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from fastapi.testclient import TestClient
    from service.config import Settings
    from service.main import create_app
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"))
    with TestClient(create_app(s)) as c:
        s.link_token(create=True)
        body = {"enabled": True, "host": "pip.example.org", "port": 18423, "mode": "relay",
                "relay_hosts": ["192.168.1.10", "pip.example.org"]}
        assert c.put("/api/v1/device/away", json=body).status_code == 422  # no relay key yet
        assert c.put("/api/v1/device/away", json={**body, "relay_key": "zz" * 16}).status_code == 422
        assert c.put("/api/v1/device/away", json={**body, "relay_hosts": ["bad host"],
                                                  "relay_key": RELAY_KEY.hex()}).status_code == 422
        r = c.put("/api/v1/device/away", json={**body, "relay_key": RELAY_KEY.hex()})
        assert r.status_code == 200, r.text
        a = r.json()
        assert a["mode"] == "relay" and a["relay_hosts"] == ["192.168.1.10", "pip.example.org"]
        assert a["relay_port"] == 18423 and a["relay_key_set"] and a["tls"] is False
        assert RELAY_KEY.hex() not in r.text  # the key never comes back
        svc = c.app.state.services
        assert svc.device_config(include_token=False)["remote"] == {"host": "pip.example.org", "port": 18423,
                                                                    "tls": False}
        assert svc._away_relay() == (["192.168.1.10", "pip.example.org"], 18423, RELAY_KEY)
        # saving again without relay_key keeps the stored key
        assert c.put("/api/v1/device/away", json=body).status_code == 200
        assert s.relay_key() == RELAY_KEY
        assert c.put("/api/v1/device/away", json={**body, "mode": "listen"}).json()["mode"] == "listen"
        assert svc._away_relay() is None
