"""Unified device transport: a reader thread feeds the protocol parser and dispatches frames.

Thread-based so the same code serves CLI tools (capture/HIL) and the asyncio host service
(which bridges callbacks onto its event loop)."""
from __future__ import annotations

import logging
import threading
import time
from abc import ABC, abstractmethod
from collections.abc import Callable

from ..protocol import FLAG_ACK_REQUIRED, Frame, FrameParser, encode

log = logging.getLogger("pip.transport")
FrameCallback = Callable[[Frame], None]


class DeviceTransport(ABC):
    kind = "DISCONNECTED"

    def __init__(self, on_frame: FrameCallback | None = None) -> None:
        self.on_frame = on_frame
        self.parser = FrameParser()
        self._seq = 1
        self._tx_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.connected = False
        self.last_rx = 0.0
        self.disconnects = 0
        self.down_at = 0.0  # monotonic time of the last link loss (lets the app ride out a quick reconnect)

    # -- subclass hooks ---------------------------------------------------------------
    @abstractmethod
    def _open(self) -> None: ...

    @abstractmethod
    def _close(self) -> None: ...

    @abstractmethod
    def _read(self) -> bytes: ...

    @abstractmethod
    def _write(self, data: bytes) -> None: ...

    # -- public API -------------------------------------------------------------------
    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name=f"pip-{self.kind}", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)
        self._safe_close()

    def send(self, ftype: int, payload: bytes = b"", ack: bool = False) -> int:
        with self._tx_lock:
            seq = self._seq
            self._seq = (self._seq + 1) & 0xFFFF or 1
            data = encode(ftype, payload, seq, FLAG_ACK_REQUIRED if ack else 0)
            if not self.connected:
                raise ConnectionError("device not connected")
            try:
                self._write(data)
            except OSError as e:
                # only the reader thread closes the link: closing a serial port under a read in progress killed
                # the reader on Windows (write timeout during an OTA reboot), and nothing ever reconnected
                self._mark_down(e, close=False)
                raise ConnectionError(str(e)) from e
            return seq

    # -- internals ----------------------------------------------------------------------
    def _safe_close(self) -> None:
        try:
            self._close()
        except OSError:
            pass
        self.connected = False

    def _mark_down(self, err: Exception, close: bool = True) -> None:
        self.down_at = time.monotonic()
        if self.connected:
            log.info("%s link down: %s", self.kind, err)
            self.disconnects += 1
        if close:
            self._safe_close()
        else:
            self.connected = False  # the reader thread closes it and opens it again

    def _run(self) -> None:
        while not self._stop.is_set():
            if not self.connected:
                try:
                    self._safe_close()  # a link a sender marked down is closed here, by this thread
                    self._open()
                    self.parser = FrameParser()
                    self.connected = True
                    log.info("%s link up", self.kind)
                except Exception as e:  # noqa: BLE001 - the reader must never die: it is the only one that reconnects
                    (log.debug if isinstance(e, OSError) else log.exception)("%s open failed: %s", self.kind, e)
                    self._stop.wait(1.0)
                    continue
            try:
                data = self._read()
            except OSError as e:
                self._mark_down(e)
                continue
            except Exception as e:  # noqa: BLE001 - e.g. a driver error from a port that vanished mid-read
                log.exception("%s read failed", self.kind)
                self._mark_down(e)
                self._stop.wait(0.2)
                continue
            if not data:
                if self.parser.buf and time.monotonic() - self.last_rx >= 0.02:
                    self._dispatch(self.parser.idle())  # stalled partial frame: resync
                continue
            self.last_rx = time.monotonic()
            self._dispatch(self.parser.feed(data))

    def _dispatch(self, frames: list[Frame]) -> None:
        for frame in frames:
            if self.on_frame:
                try:
                    self.on_frame(frame)
                except Exception:  # never let a handler kill the reader thread
                    log.exception("frame handler failed")
