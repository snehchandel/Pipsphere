"""Timer, step and button actions (host mirror of the firmware gesture matrix, spec 5.3)."""
from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from ..calendar.agenda import logical_today

if TYPE_CHECKING:
    from .manager import DeviceStateManager

KEY, BOOT = 0, 1
SHORT, DOUBLE, HOLD_START, HOLD_END, RESCUE = 1, 2, 3, 4, 5


def split_calc(remaining_sec: int) -> tuple[int, int]:
    """Same rule as firmware lt_split_calc: never loses work, each half >= 120 s."""
    cur = max(120, remaining_sec // 2)
    nxt = max(120, remaining_sec - cur)
    return cur, nxt


class ActionsMixin:
    # ---- activation ----------------------------------------------------------------------
    def activate_task(self: DeviceStateManager, tid: str) -> None:
        with self.lock:
            task = self.tasks.get_task(tid)
            if task is None:
                raise KeyError(tid)
            self.tasks.set_active(tid)
            step = next((s for s in task["steps"] if s["status"] != "COMPLETED"), None)
            self._load_step(step, tid)
            self.overlay = None
            self.changed()

    def _load_step(self: DeviceStateManager, step: dict[str, Any] | None, tid: str | None) -> None:
        if step is None:
            self.timer.load(0, 0, "STOPPED")
            self.device.update(active_task_id=tid, active_step_id=None)
            return
        self.tasks.set_step_status(step["id"], "ACTIVE")
        self.timer.load(step["remaining_sec"] * 1000, step["duration_min"] * 60_000, "PAUSED")
        self.device.update(active_task_id=tid, active_step_id=step["id"])

    # ---- timer ------------------------------------------------------------------------------
    def timer_start(self: DeviceStateManager) -> bool:
        with self.lock:
            if self.active_step() is None:
                return False
            if self.overlay in ("STEP_DONE", "BREAK"):
                self.overlay = None
                self.brk.stop()
            ok = self.timer.start()
            self.changed()
            return ok

    def timer_pause(self: DeviceStateManager) -> bool:
        with self.lock:
            ok = self.timer.pause()
            self.changed()
            return ok

    def timer_toggle(self: DeviceStateManager) -> None:
        if self.timer.state == "RUNNING":
            self.timer_pause()
        else:
            self.timer_start()

    def timer_reset(self: DeviceStateManager) -> None:
        """Restart (Focus page): the step on the timer gets its full time again, paused."""
        with self.lock:
            st = self.active_step()
            if st:
                self.timer.load(st["duration_min"] * 60_000, st["duration_min"] * 60_000, "PAUSED")
                self.tasks.set_step_remaining(st["id"], st["duration_min"] * 60)
            self.changed()

    def add_time(self: DeviceStateManager, minutes: int = 5) -> bool:
        """+5 min (Focus page): not finished in time. The step on the timer gets the extra minutes, running or paused
        as it was. On the Step done screen (the time ran out, or Complete came too soon) the step just ticked off
        comes back with the extra minutes, running; the step that was lined up waits as the next one again."""
        minutes = max(1, min(60, int(minutes)))
        add_ms = minutes * 60_000
        with self.lock:
            if self.overlay == "STEP_DONE":
                done = self.tasks.get_step(self.done_step_id) if self.done_step_id else None
                if done is None or self.redo_step(done["id"]) is None:
                    return False
                self.timer.load(add_ms, add_ms, "PAUSED")
                self.tasks.set_step_remaining(done["id"], minutes * 60)
                self.timer.start()
                self.set_ack(f"+{minutes} min: {done['title']}")
                self.changed(added_time=done["id"])
                return True
            st = self.active_step()
            if st is None or self.overlay == "BREAK":
                return False
            running = self.timer.state == "RUNNING"
            left = self.timer.remaining_ms + add_ms
            self.timer.load(left, self.timer.total_ms + add_ms, "PAUSED")
            if running:
                self.timer.start()
            self.tasks.set_step_minutes(st["id"], st["duration_min"] + minutes, left // 1000)
            self.changed(added_time=st["id"])
            return True

    def start_break(self: DeviceStateManager, minutes: int = 5) -> None:
        with self.lock:
            self.timer.pause()
            self.brk.load(minutes * 60_000, minutes * 60_000, "RUNNING")
            self.brk.start()
            self.overlay = "BREAK"
            self.changed()

    def end_break(self: DeviceStateManager) -> None:
        with self.lock:
            self.brk.stop()
            self.overlay = None
            self.changed()

    # ---- steps --------------------------------------------------------------------------------
    def complete_step(self: DeviceStateManager, step_id: str | None = None) -> dict[str, Any] | None:
        with self.lock:
            step = self.tasks.get_step(step_id) if step_id else self.active_step()
            if step is None or step["status"] == "COMPLETED":
                return None
            self.tasks.set_step_status(step["id"], "COMPLETED", 0)
            self.done_title = step["title"]
            self.done_step_id = step["id"]
            task = self.tasks.get_task(step["task_id"])
            nxt = next((s for s in (task or {}).get("steps", []) if s["status"] == "PENDING"), None)
            active = self.device.state().get("active_task_id") == step["task_id"]
            if active:
                if nxt is None:
                    if (task or {}).get("rrule_days"):
                        today = datetime.now(self.tz).date().isoformat()
                        self.tasks.mark_occurrence(step["task_id"], today, True)
                        self.tasks.reset_steps(step["task_id"])
                    else:
                        self.tasks.update_task(step["task_id"], status="COMPLETED")
                    self._load_step(None, None)
                else:
                    self.tasks.set_step_status(nxt["id"], "PENDING")
                    self.timer.load(nxt["remaining_sec"] * 1000, nxt["duration_min"] * 60_000, "PAUSED")
                    self.device.update(active_step_id=nxt["id"])
                self.overlay = "STEP_DONE"
            self.changed(completed_step=step["id"])
            return step

    def redo_step(self: DeviceStateManager, step_id: str) -> dict[str, Any] | None:
        """Back to a step that was ticked off (by mistake, or it needs doing again): it becomes the current step with
        its full time, paused. The step that was in front of you keeps the time it had left and waits as the next one,
        so nothing is lost; a task that was finished is open again."""
        with self.lock:
            step = self.tasks.get_step(step_id)
            if step is None or step["status"] != "COMPLETED":
                return None
            tid = step["task_id"]
            cur = self.active_step()
            if cur is not None and cur["id"] != step_id:
                self.timer.pause()
                self.tasks.set_step_remaining(cur["id"], self.timer.remaining_ms // 1000)
                self.tasks.set_step_status(cur["id"], "PENDING")
            self.tasks.set_step_status(step_id, "PENDING", step["duration_min"] * 60)
            self.tasks.set_active(tid)
            self._load_step(self.tasks.get_step(step_id), tid)
            if self.overlay in ("STEP_DONE", "BREAK"):
                self.overlay = None
                self.brk.stop()
            self.set_ack(f"Again: {step['title']}")
            self.changed(reopened_step=step_id)
            return self.tasks.get_step(step_id)

    def park_active_task(self: DeviceStateManager, tid: str | None = None) -> str | None:
        """Send a task (default: the one in progress) back to the parked tangents. Its steps and the time left on
        the current one are kept; promoting the parked note resumes exactly where it stopped."""
        with self.lock:
            task = self.tasks.get_task(tid) if tid else self.active_task()
            if task is None or task["status"] in ("COMPLETED", "ARCHIVED"):
                return None
            if self.device.state().get("active_task_id") == task["id"]:
                st = self.active_step()
                if st:
                    self.tasks.set_step_remaining(st["id"], self.timer.remaining_ms // 1000)
                    self.tasks.set_step_status(st["id"], "PENDING")
                self.timer.load(0, 0, "STOPPED")
                self.brk.stop()
                if self.overlay in ("STEP_DONE", "BREAK"):
                    self.overlay = None
                self.device.update(active_task_id=None, active_step_id=None)
            left = [s for s in self.tasks.steps(task["id"]) if s["status"] != "COMPLETED"]
            todo = "; ".join(f"{s['title']} ({s['duration_min']} min)" for s in left)
            self.tasks.update_task(task["id"], status="ARCHIVED")
            pid = self.tasks.park(task["title"][:64], f"{task['title']}. Left to do: {todo}" if todo else task["title"],
                                  task_id=task["id"])
            self.set_ack("Parked for later")
            self.changed("task_parked", task_id=task["id"], parked_id=pid)
            return pid

    def move_task(self: DeviceStateManager, tid: str, day: str) -> bool:
        """Another day (drag on Today: -> Tomorrow). The task in progress is set down first, keeping its time left."""
        with self.lock:
            task = self.tasks.get_task(tid)
            if task is None:
                return False
            today = datetime.now(self.tz).date().isoformat()
            if day != today and self.device.state().get("active_task_id") == tid:
                st = self.active_step()
                if st:
                    self.tasks.set_step_remaining(st["id"], self.timer.remaining_ms // 1000)
                    self.tasks.set_step_status(st["id"], "PENDING")
                self.timer.load(0, 0, "STOPPED")
                self.brk.stop()
                if self.overlay in ("STEP_DONE", "BREAK"):
                    self.overlay = None
                self.device.update(active_task_id=None, active_step_id=None)
                self.tasks.update_task(tid, status="SCHEDULED")
            self.tasks.update_task(tid, target_date=day)
            self.changed("task_moved", task_id=tid, date=day)
            return True

    def resume_parked_task(self: DeviceStateManager, pid: str) -> str | None:
        """A parked task that kept its steps comes back as it was (today, and active if nothing else is)."""
        with self.lock:
            p = self.tasks.get_parked(pid)
            if p is None or not p.get("task_id") or self.tasks.get_task(p["task_id"]) is None:
                return None
            tid = str(p["task_id"])
            today = datetime.now(self.tz).date().isoformat()
            self.tasks.update_task(tid, status="SCHEDULED", target_date=today)
            self.tasks.set_parked_status(pid, "PROMOTED")
            if self.active_step() is None:
                self.activate_task(tid)
            else:
                self.changed()
            return tid

    def start_next_step(self: DeviceStateManager) -> None:
        with self.lock:
            st = self.active_step()
            self.overlay = None
            if st:
                self.tasks.set_step_status(st["id"], "ACTIVE")
                self.timer.start()
            self.changed()

    def rescue_split(self: DeviceStateManager, step_id: str | None = None,
                     remaining_sec: int | None = None) -> tuple[int, int] | None:
        with self.lock:
            step = self.tasks.get_step(step_id) if step_id else self.active_step()
            if step is None or step["status"] == "COMPLETED":
                return None
            is_active = (self.active_step() or {}).get("id") == step["id"]
            rem = remaining_sec if remaining_sec is not None else (
                (self.timer.remaining_ms + 999) // 1000 if is_active else step["remaining_sec"])
            cur, nxt = split_calc(rem)
            self.tasks.split_step(step["id"], cur, nxt)
            if is_active:
                state = "RUNNING" if self.timer.state == "RUNNING" else "PAUSED"
                self.timer.load(cur * 1000, cur * 1000, "PAUSED")
                if state == "RUNNING":
                    self.timer.start()
            self.changed(split_step=step["id"])
            return cur, nxt

    def set_step_minutes(self: DeviceStateManager, step_id: str, minutes: int) -> dict[str, Any] | None:
        """The user picks a step's length (Focus page). A step not started yet gets the full new time. The step on
        the timer keeps the time already spent: the time left grows or shrinks by the difference (at least a
        minute stays), running or paused as it was."""
        with self.lock:
            step = self.tasks.get_step(step_id)
            if step is None or step["status"] == "COMPLETED":
                return None
            is_active = (self.active_step() or {}).get("id") == step_id
            if is_active:
                spent = max(0, self.timer.total_ms - self.timer.remaining_ms)
                left = max(60_000, minutes * 60_000 - spent)
                running = self.timer.state == "RUNNING"
                self.timer.load(left, max(minutes * 60_000, left + spent), "PAUSED")
                if running:
                    self.timer.start()
                self.tasks.set_step_minutes(step_id, minutes, left // 1000)
            else:
                self.tasks.set_step_minutes(step_id, minutes, minutes * 60)
            self.changed(step_minutes=step_id)
            return self.tasks.get_step(step_id)

    @staticmethod
    def _placeholder(task: dict[str, Any]) -> dict[str, Any] | None:
        """The open step that is just the task's own name (a reminder or a note made into a task): a stand-in until
        the task has real steps. The task's name is the bucket the steps sit in."""
        name = task["title"].strip().lower()
        return next((s for s in task["steps"] if s["status"] != "COMPLETED" and s["title"].strip().lower() == name), None)

    def _hand_over(self: DeviceStateManager, ph: dict[str, Any], sid: str, tid: str) -> None:
        """The placeholder goes and step `sid` takes its place in the order and on the timer: the time already spent
        on the placeholder counts on the new step (at least a minute stays), running or paused as it was."""
        on_timer = (self.active_step() or {}).get("id") == ph["id"]
        running = on_timer and self.timer.state == "RUNNING"
        spent = (self.timer.total_ms - self.timer.remaining_ms) if on_timer else \
            max(0, ph["duration_min"] * 60 - ph["remaining_sec"]) * 1000
        self.tasks.delete_step(ph["id"])
        ids = [s["id"] for s in self.tasks.steps(tid) if s["id"] != sid]
        ids.insert(min(ph["position"], len(ids)), sid)
        self.tasks.reorder_steps(tid, ids)
        new = self.tasks.get_step(sid) or {}
        total = int(new.get("duration_min") or 1) * 60_000
        left = max(60_000, total - spent) if spent else total
        self.tasks.set_step_remaining(sid, left // 1000)
        if on_timer:
            self.tasks.set_step_status(sid, "ACTIVE")
            self.timer.load(left, max(total, left), "PAUSED")
            self.device.update(active_task_id=tid, active_step_id=sid)
            if running:
                self.timer.start()

    def add_step(self: DeviceStateManager, tid: str, title: str, minutes: int) -> dict[str, Any] | None:
        """The user adds a step by hand (after the others). The first real step replaces the task-name placeholder
        and takes over its time. A finished task is open again; a task in focus with every step done puts the new
        one on the timer."""
        with self.lock:
            task = self.tasks.get_task(tid)
            if task is None:
                return None
            ph = self._placeholder(task) if title.strip().lower() != task["title"].strip().lower() else None
            sid = self.tasks.add_step(tid, title, minutes)
            if ph:
                self._hand_over(ph, sid, tid)
            if task["status"] == "COMPLETED":
                self.tasks.update_task(tid, status="SCHEDULED")
            if self.device.state().get("active_task_id") == tid and self.active_step() is None:
                self._load_step(self.tasks.get_step(sid), tid)
            self.changed(step_added=sid)
            return self.tasks.get_step(sid)

    def drop_placeholder_steps(self: DeviceStateManager) -> int:
        """Tasks where the task-name placeholder sits beside real open steps (made before the hand-over existed):
        the next open step takes its place and its time. Returns how many tasks changed."""
        n = 0
        with self.lock:
            for task in self.tasks.list_tasks(include_done=False):
                ph = self._placeholder(task)
                other = next((s for s in task["steps"] if s["status"] != "COMPLETED" and s["id"] != (ph or {}).get("id")), None)
                if ph and other:
                    self._hand_over(ph, other["id"], task["id"])
                    n += 1
            if n:
                self.changed()
        return n

    def remove_step(self: DeviceStateManager, sid: str) -> str:
        """The user removes a step: "ok", "missing", or "last" (a task keeps at least one step; delete the task
        instead). Removing the step on the timer moves the timer to the next open step, paused."""
        with self.lock:
            step = self.tasks.get_step(sid)
            if step is None:
                return "missing"
            tid = step["task_id"]
            if len(self.tasks.steps(tid)) <= 1:
                return "last"
            on_timer = (self.active_step() or {}).get("id") == sid
            self.tasks.delete_step(sid)
            if on_timer:
                self.timer.load(0, 0, "STOPPED")
                nxt = next((s for s in self.tasks.steps(tid) if s["status"] != "COMPLETED"), None)
                if nxt is None:  # only finished steps were left: the task is done
                    self.tasks.update_task(tid, status="COMPLETED")
                    self._load_step(None, None)
                else:
                    self._load_step(nxt, tid)
            self.changed(step_removed=sid)
            return "ok"

    # ---- device buttons ---------------------------------------------------------------------------
    def apply_button(self: DeviceStateManager, btn: int, gesture: int, flags: int = 0) -> str:
        """Apply a device BTN_EVENT with exactly the firmware's semantics. Returns an action label."""
        with self.lock:
            if self.error and not self.ringing and gesture in (SHORT, DOUBLE):
                self.clear_error()
                return "error_dismiss"
            if self.ringing:
                if gesture == HOLD_END:
                    return "ignored"
                snooze = btn == KEY and gesture == SHORT
                self.ack_alarm(snooze)
                return "alarm_snooze" if snooze else "alarm_dismiss"
            if btn == KEY:
                if gesture == SHORT:
                    if self.overlay == "NEEDS_CONFIRMATION":
                        self.dismiss_pending()
                        return "confirm_dismiss"
                    if self.overlay == "STEP_DONE":
                        self.start_next_step()
                        return "next_step"
                    self.timer_toggle()
                    return "timer_toggle"
                if gesture == DOUBLE:
                    if self.page == "FOCUS" and self.ui_state() == "PAUSED":  # Restart (ADR-057): full time again
                        self.timer_reset()
                        return "restart"
                    self.page = "AGENDA" if self.page == "FOCUS" else "FOCUS"
                    self.changed()
                    return "page_toggle"
                # KEY hold opens the device-local activity picker; recording state is driven by
                # AUDIO_START / AUDIO_END frames (VoicePipeline), not by the hold gesture itself.
                return "ignored"
            if gesture == RESCUE:
                if self.page == "AGENDA":  # BOOT hold on the calendar page: read my day (Services starts it)
                    return "read_day"
                return "split" if self.rescue_split() else "ignored"
            if gesture == DOUBLE:  # BOOT double-click: park the task in progress for later
                return "park" if self.park_active_task() else "ignored"
            if gesture != SHORT:
                return "ignored"
            if self.page == "AGENDA":
                self.page = "FOCUS"
                self.changed()
                return "page_focus"
            if self.overlay == "NEEDS_CONFIRMATION":
                self.confirm_pending()
                return "confirm"
            if self.overlay == "STEP_DONE":
                self.start_break()
                return "break"
            if self.overlay == "BREAK":
                self.end_break()
                return "break_end"
            if self.active_step():
                self.complete_step()
                return "complete"
            return "ignored"

    # ---- periodic --------------------------------------------------------------------------------
    def tick(self: DeviceStateManager) -> bool:
        """Called ~1 Hz. Returns True if canonical state changed."""
        with self.lock:
            self.expire_ack()  # silent: the device drops the toast on its own timer
            if self.expire_test_ring() or self.check_stuck():
                return True
            if self.timer.expired():
                self.timer.stop()
                self.complete_step()
                return True
            if self.overlay == "BREAK" and self.brk.expired():
                self.end_break()
                return True
            # a new day (midnight, or the user's own start of day): PIP gets the new today + coming up
            day = logical_today(datetime.now(self.tz), self.day_window[1])
            if self._day_key is not None and day != self._day_key:
                self._day_key = day
                self.changed("day_changed", day=day.isoformat())
                return True
            self._day_key = day
            return False
