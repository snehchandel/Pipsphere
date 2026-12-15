#!/usr/bin/env python3
"""PIP relay (ADR-065): a rendezvous point on an always-on server, so PIP on a phone hotspot and the PC app can
reach each other while neither accepts connections from the internet.

Both sides dial OUT to this relay on one TCP port. The relay tells them apart by their first bytes:

  PIP  starts with a protocol frame (AA 55 ...): its ordinary away-link AUTH_CHALLENGE (ADR-035).
  PC   starts with b"PIPRELAY1". The relay answers a 16-byte nonce; the PC answers
       HMAC-SHA256(relay key, b"PIP-RELAY-PC" | nonce). Accepted: one byte 0x02, then the PC's connection is
       "parked". While parked the relay sends 0x00 every PING_S seconds.

When PIP dials in, the relay takes the newest parked PC connection, sends it 0x01 followed by PIP's first bytes, and
from then on copies bytes both ways untouched. PIP and the PC then run the away-link handshake end to end: both prove
the link token, and every frame is an AES-256-GCM record, so the relay sees neither words nor audio and cannot pose
as either side. The relay key only stops strangers from parking fake "PC" connections that would swallow PIP's dial.
The PC opens a new parked connection as soon as one is used.

Python 3.11+ standard library only, so a plain server can run it under systemd:
  python3 pip_relay.py --port 18423 --key-file /path/to/key      (key file: 64 hex characters)
With systemd LoadCredential=key:..., the key is read from $CREDENTIALS_DIRECTORY/key.
"""
from __future__ import annotations

import argparse
import asyncio
import collections
import hashlib
import hmac
import logging
import os
import time
from pathlib import Path

MAGIC = b"PIPRELAY1"
PIP_SYNC = b"\xaa\x55"
PARKED_OK, JOINED, PING = b"\x02", b"\x01", b"\x00"
HELLO_S = 5.0            # time to say who you are (and for the PC, to answer the nonce)
PING_S = 20.0            # keep-alive to a parked PC (the PC redials after 60 s without one)
IDLE_S = 180.0           # a joined session with no bytes either way is closed (the PC heartbeats every second)
MAX_PARKED = 4           # parked PC connections kept (newest wins)
MAX_HALF_OPEN = 16       # connections that have not said who they are yet
MAX_SESSIONS = 4         # joined PIP <-> PC sessions at once
BAN_FAILS, BAN_S = 5, 600.0  # wrong relay key this often from one address -> ignored for a while

log = logging.getLogger("pip-relay")


def pc_proof(key: bytes, nonce: bytes) -> bytes:
    return hmac.new(key, b"PIP-RELAY-PC" + nonce, hashlib.sha256).digest()


class Parked:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, peer: str) -> None:
        self.reader, self.writer, self.peer = reader, writer, peer
        self.joined = asyncio.Event()
        self.done = asyncio.Event()


class Relay:
    def __init__(self, key: bytes) -> None:
        if len(key) < 16:
            raise ValueError("relay key too short")
        self.key = key
        self.parked: collections.deque[Parked] = collections.deque()
        self.half_open = 0
        self.sessions = 0
        self.fails: dict[str, list[float]] = {}
        self.stats = {"pc_parked": 0, "pc_rejected": 0, "pip_joined": 0, "pip_no_pc": 0, "dropped": 0}

    # ---- entry ----------------------------------------------------------------------------------------------
    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        addr = writer.get_extra_info("peername") or ("?", 0)
        ip, peer = str(addr[0]), f"{addr[0]}:{addr[1]}"
        if self.half_open >= MAX_HALF_OPEN or self._banned(ip):
            self.stats["dropped"] += 1
            await _close(writer)
            return
        self.half_open += 1
        counted = True
        try:
            first = await asyncio.wait_for(reader.readexactly(2), HELLO_S)
            if first == PIP_SYNC:
                self.half_open -= 1
                counted = False
                await self._pip(reader, writer, peer, first)
            elif first == MAGIC[:2]:
                rest = await asyncio.wait_for(reader.readexactly(len(MAGIC) - 2), HELLO_S)
                if first + rest != MAGIC:
                    raise ValueError("bad hello")
                parked = await self._pc_auth(reader, writer, ip, peer)
                self.half_open -= 1
                counted = False
                if parked:
                    await self._park(parked)
                    return
            await _close(writer)
        except (TimeoutError, asyncio.IncompleteReadError, ConnectionError, OSError, ValueError):
            await _close(writer)
        finally:
            if counted:
                self.half_open -= 1

    # ---- PC side ----------------------------------------------------------------------------------------------
    async def _pc_auth(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, ip: str,
                       peer: str) -> Parked | None:
        nonce = os.urandom(16)
        writer.write(nonce)
        await writer.drain()
        proof = await asyncio.wait_for(reader.readexactly(32), HELLO_S)
        if not hmac.compare_digest(proof, pc_proof(self.key, nonce)):
            self.stats["pc_rejected"] += 1
            self.fails.setdefault(ip, []).append(time.monotonic())
            log.warning("PC hello with a wrong relay key from %s", peer)
            return None
        writer.write(PARKED_OK)
        await writer.drain()
        return Parked(reader, writer, peer)

    async def _park(self, p: Parked) -> None:
        self.parked.append(p)
        self.stats["pc_parked"] += 1
        while len(self.parked) > MAX_PARKED:
            old = self.parked.popleft()
            await _close(old.writer)
        try:
            while not p.joined.is_set():
                try:
                    await asyncio.wait_for(p.joined.wait(), PING_S)
                except TimeoutError:
                    p.writer.write(PING)
                    await p.writer.drain()
            await p.done.wait()  # the PIP side copies the bytes and closes both ends
        except (ConnectionError, OSError):
            pass
        finally:
            if p in self.parked:
                self.parked.remove(p)
            if not p.joined.is_set():
                await _close(p.writer)

    # ---- PIP side ----------------------------------------------------------------------------------------------
    async def _pip(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, peer: str,
                   first: bytes) -> None:
        pc = None
        while self.parked and pc is None and self.sessions < MAX_SESSIONS:
            cand = self.parked.pop()  # newest first: the most likely to be alive
            if not cand.writer.is_closing():
                pc = cand
        if pc is None:
            self.stats["pip_no_pc"] += 1
            log.info("PIP from %s: no PC waiting", peer)
            await _close(writer)
            return
        self.sessions += 1
        self.stats["pip_joined"] += 1
        pc.joined.set()
        log.info("PIP from %s joined with the PC at %s", peer, pc.peer)
        try:
            pc.writer.write(JOINED + first)
            await pc.writer.drain()
            await asyncio.gather(_pump(reader, pc.writer), _pump(pc.reader, writer))
        except (ConnectionError, OSError):
            pass
        finally:
            self.sessions -= 1
            await _close(writer)
            await _close(pc.writer)
            pc.done.set()
            log.info("session %s <-> %s ended", peer, pc.peer)

    def _banned(self, ip: str) -> bool:
        now = time.monotonic()
        recent = [t for t in self.fails.get(ip, []) if now - t < BAN_S]
        if recent:
            self.fails[ip] = recent
        else:
            self.fails.pop(ip, None)
        return len(recent) >= BAN_FAILS


async def _pump(src: asyncio.StreamReader, dst: asyncio.StreamWriter) -> None:
    try:
        while True:
            data = await asyncio.wait_for(src.read(16384), IDLE_S)
            if not data:
                break
            dst.write(data)
            await dst.drain()
    except (TimeoutError, ConnectionError, OSError):
        pass
    finally:
        await _close(dst)


async def _close(w: asyncio.StreamWriter) -> None:
    try:
        w.close()
        await asyncio.wait_for(w.wait_closed(), 2.0)
    except (TimeoutError, ConnectionError, OSError):
        pass


def load_key(path: str | None) -> bytes:
    if not path:
        cred = os.environ.get("CREDENTIALS_DIRECTORY")
        path = os.path.join(cred, "key") if cred else None
    if not path:
        raise SystemExit("no relay key: pass --key-file or run under systemd with LoadCredential=key:...")
    text = Path(path).read_text(encoding="ascii").strip()
    try:
        key = bytes.fromhex(text)
    except ValueError as e:
        raise SystemExit("relay key file must hold hex characters") from e
    if len(key) < 16:
        raise SystemExit("relay key must be at least 32 hex characters")
    return key


async def serve(relay: Relay, host: str, port: int) -> None:
    srv = await asyncio.start_server(relay.handle, host, port, reuse_address=True)
    log.info("PIP relay listening on %s:%d", host, port)
    async with srv:
        await srv.serve_forever()


def main() -> None:
    ap = argparse.ArgumentParser(description="PIP relay: joins PIP's away link with the PC app")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=18423)
    ap.add_argument("--key-file")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    asyncio.run(serve(Relay(load_key(a.key_file)), a.host, a.port))


if __name__ == "__main__":
    main()
