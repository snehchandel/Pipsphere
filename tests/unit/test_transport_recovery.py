"""The link's reader thread is the only one that closes and reopens it, and it never dies.

Seen on hardware: a USB write timed out while PIP rebooted after an OTA update; the sending thread closed the serial
port while the reader thread was reading it, the reader died with a driver error, and the PC never reconnected
(neither USB nor Wi-Fi) until the app was restarted."""
from __future__ import annotations

import threading
import time

import pytest
from service.transport.base import DeviceTransport


class FlakyTransport(DeviceTransport):
    kind = "TEST"

    def __init__(self) -> None:
        super().__init__()
        self.opens = 0
        self.close_threads: list[str] = []
        self.fail_write = False
        self.boom_reads = 0  # reads that raise a non-OSError (a driver error from a port that vanished)

    def _open(self) -> None:
        self.opens += 1

    def _close(self) -> None:
        self.close_threads.append(threading.current_thread().name)

    def _read(self) -> bytes:
        if self.boom_reads:
            self.boom_reads -= 1
            raise TypeError("handle is None")
        time.sleep(0.01)
        return b""

    def _write(self, data: bytes) -> None:
        if self.fail_write:
            raise OSError("Write timeout")


def _wait(cond, timeout: float = 3.0) -> bool:  # type: ignore[no-untyped-def]
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


def test_write_timeout_reconnects_and_only_the_reader_closes() -> None:
    t = FlakyTransport()
    t.start()
    try:
        assert _wait(lambda: t.connected and t.opens == 1)
        t.fail_write = True
        with pytest.raises(ConnectionError):
            t.send(0x00, b"")
        assert "MainThread" not in t.close_threads  # the sender never closes the port itself
        t.fail_write = False
        assert _wait(lambda: t.connected and t.opens >= 2)  # the reader closed it and opened it again
        assert t.disconnects == 1
        assert t.close_threads and all(name.startswith("pip-") for name in t.close_threads)
    finally:
        t.stop()


def test_a_strange_read_error_does_not_kill_the_reader() -> None:
    t = FlakyTransport()
    t.start()
    try:
        assert _wait(lambda: t.connected)
        t.boom_reads = 2
        assert _wait(lambda: t.boom_reads == 0 and t.connected and t.opens >= 3)
        assert t._thread is not None and t._thread.is_alive()
    finally:
        t.stop()
