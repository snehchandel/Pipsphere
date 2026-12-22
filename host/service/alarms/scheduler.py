"""AlarmScheduler: fires due alarms exactly once per occurrence (survives host restarts via last_fired_utc)."""
from __future__ import annotations

import logging
from datetime import UTC, datetime

from ..state.manager import DeviceStateManager
from .schedule import due_alarms, fmt_utc

log = logging.getLogger("pip.alarms")
RING_TIME_S = 120.0  # script + a minute of chimes (alarms/audio.py), with room to spare


class AlarmScheduler:
    def __init__(self, manager: DeviceStateManager) -> None:
        self.m = manager
        self.missed: list[str] = []

    def check(self, now: datetime | None = None) -> list[str]:
        now = now or datetime.now(UTC)
        fired: list[str] = []
        for a in due_alarms(self.m.alarms.list(), now):
            r = self.m.ringing
            if r and not a["_late"]:
                if self.m.clock() - r["since"] < RING_TIME_S:
                    continue  # one alarm at a time: this one fires on a later check
                self.m.ack_alarm(False)  # nobody answered and it went quiet long ago: it must not swallow this one
            self.m.alarms.update(a["id"], last_fired_utc=fmt_utc(a["_occurrence"]))
            if a["_late"]:
                # host was off when it was due: never ring a stale alarm, keep a calm note instead
                self.missed.append(a["id"])
                if a["schedule_kind"] == "ONCE":
                    self.m.alarms.update(a["id"], ack_state="MISSED", enabled=0)
                self.m.db.log("INFO", "alarm", f"missed alarm {a['id']} (host offline)")
                continue
            self.m.ring(a)
            fired.append(a["id"])
        return fired

    def test(self, alarm_id: str) -> bool:
        a = self.m.alarms.get(alarm_id)
        if a is None:
            return False
        self.m.ring(a, test=True)
        return True
