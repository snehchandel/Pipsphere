"""Moves for when a step won't start (task initiation): none of them plans with AI (ADR-013), each is one click.

- starter: a 2-minute "just start" step in front of the current one, on the timer at once (the 2-minute rule;
  Fogg's tiny habits). The real step keeps all its time and comes next: the work moves, it never disappears.
- capture: write the distracting thought down as a parked tangent and keep going (the "distractibility delay"
  of CBT for adult ADHD, Safren et al.). No AI, no planning: just a line in Parked.
- cue: say when and where you'll do it ("When I sit down after lunch, I'll open the draft"), an implementation
  intention kept as the task's cue (Gollwitzer & Sheeran 2006).
Breaking a step into smaller ones is the existing Kimi breakdown and Cut in half."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..storage.db import new_id, utcnow

if TYPE_CHECKING:
    from ..state.manager import DeviceStateManager

STARTER_SEC = 120


def starter_title(step_title: str) -> str:
    base = step_title.strip()
    return f"Just start: {base}"[:120] if not base.lower().startswith("just start") else base[:120]


def add_starter(m: DeviceStateManager, step_id: str | None = None, run: bool = True) -> dict[str, Any] | None:
    """Put a 2-minute starter in front of the step (default: the one in focus). If that step is in focus the starter
    takes its place on the timer (and starts when `run`); the step keeps the time it had left."""
    with m.lock:
        step = m.tasks.get_step(step_id) if step_id else m.active_step()
        if step is None or step["status"] == "COMPLETED":
            return None
        is_active = (m.active_step() or {}).get("id") == step["id"]
        sid = new_id("step")
        with m.db.tx() as c:
            c.execute("UPDATE steps SET position=position+1 WHERE task_id=? AND position>=?",
                      (step["task_id"], step["position"]))
            c.execute("INSERT INTO steps(id,task_id,position,title,duration_min,is_starter,remaining_sec,status,activity)"
                      " VALUES (?,?,?,?,2,1,?,'PENDING',?)",
                      (sid, step["task_id"], step["position"], starter_title(step["title"]), STARTER_SEC,
                       step.get("activity")))
            c.execute("UPDATE tasks SET revision=revision+1, updated_at=? WHERE id=?", (utcnow(), step["task_id"]))
        if is_active:
            m.tasks.set_step_status(step["id"], "PENDING", m.timer.remaining_ms // 1000)
            m.tasks.set_step_status(sid, "ACTIVE")
            m.timer.load(STARTER_SEC * 1000, STARTER_SEC * 1000, "PAUSED")
            m.device.update(active_step_id=sid)
            if m.overlay in ("STEP_DONE", "BREAK"):
                m.overlay = None
                m.brk.stop()
            if run:
                m.timer.start()
        m.set_ack("Just 2 minutes. Start now")
        m.changed("step_starter", step_id=sid)
        return m.tasks.get_step(sid)


def capture(m: DeviceStateManager, text: str) -> str:
    """A distracting thought, parked as it was said (no AI), while the step stays on the timer."""
    words = " ".join(text.split())
    with m.lock:
        pid = m.tasks.park(words[:64], words[:2000])
        m.set_ack("Parked. Back to the step")
        m.changed("parked_capture", parked_id=pid)
    return pid


def set_cue(m: DeviceStateManager, task_id: str, cue: str) -> bool:
    with m.lock:
        ok = m.tasks.update_task(task_id, if_then_cue=" ".join(cue.split())[:200])
        if ok:
            m.changed()
        return ok
