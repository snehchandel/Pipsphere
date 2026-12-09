"""Going back to a step that was ticked off: it becomes the current step again, and nothing else is lost."""
from __future__ import annotations

from fastapi.testclient import TestClient
from service.config import Settings
from service.main import create_app
from service.planner.schema import PlannerOutputV1


def _plan() -> PlannerOutputV1:
    return PlannerOutputV1.model_validate({"intent": "CREATE_TASK", "active_task": {"title": "Tidy the shed", "steps": [
        {"title": "Open the shed door", "duration_min": 2, "is_starter": True},
        {"title": "Sort the tools into boxes", "duration_min": 10}, {"title": "Sweep the floor", "duration_min": 5}]}})


def _status(manager, tid):  # type: ignore[no-untyped-def]
    return [s["status"] for s in manager.tasks.get_task(tid)["steps"]]


def test_redo_a_done_step_keeps_the_time_left_on_the_current_one(manager) -> None:  # type: ignore[no-untyped-def]
    tid = manager.commit_plan(_plan(), "shed")["task_id"]
    first, second, _ = manager.tasks.get_task(tid)["steps"]
    manager.complete_step()  # starter done -> STEP_DONE, the tools step is next
    manager.timer_start()
    manager._clock["t"] += 60
    assert manager.redo_step(first["id"]) is not None
    assert manager.active_step()["id"] == first["id"] and manager.ui_state() != "STEP_DONE"
    assert manager.timer.state == "PAUSED" and manager.timer.remaining_ms == 2 * 60_000  # its full time again
    kept = manager.tasks.get_step(second["id"])
    assert kept["status"] == "PENDING" and 0 < kept["remaining_sec"] <= 600  # the step you were on keeps its time
    assert manager.ack["text"].startswith("Again: Open the shed door")
    assert manager.redo_step(first["id"]) is None  # not completed any more
    manager.complete_step()  # redone -> back to the tools step, in list order
    assert manager.active_step()["id"] == second["id"]
    assert manager.timer.remaining_ms == kept["remaining_sec"] * 1000


def test_redo_reopens_a_finished_task(manager) -> None:  # type: ignore[no-untyped-def]
    tid = manager.commit_plan(_plan(), "shed")["task_id"]
    for _ in range(3):
        manager.complete_step()
    assert manager.tasks.get_task(tid)["status"] == "COMPLETED" and manager.active_task() is None
    last = manager.tasks.get_task(tid)["steps"][-1]
    manager.redo_step(last["id"])
    assert manager.tasks.get_task(tid)["status"] == "ACTIVE" and manager.active_task()["id"] == tid
    assert _status(manager, tid) == ["COMPLETED", "COMPLETED", "ACTIVE"]


def test_redo_route(tmp_path) -> None:  # type: ignore[no-untyped-def]
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"))
    with TestClient(create_app(s)) as c:
        m = c.app.state.services.manager  # type: ignore[attr-defined]
        tid = m.commit_plan(_plan(), "shed")["task_id"]
        first = m.tasks.get_task(tid)["steps"][0]
        assert c.post(f"/api/v1/steps/{first['id']}/redo").status_code == 409  # still in progress, not done
        m.complete_step()
        st = c.post(f"/api/v1/steps/{first['id']}/redo").json()
        assert st["active_step_id"] == first["id"]
        assert c.post("/api/v1/steps/nope/redo").status_code == 409


def test_add_time_to_the_running_step(manager) -> None:  # type: ignore[no-untyped-def]
    tid = manager.commit_plan(_plan(), "shed")["task_id"]
    first = manager.tasks.get_task(tid)["steps"][0]
    manager.timer_start()
    manager._clock["t"] += 60  # 1 of 2 minutes gone
    assert manager.add_time(5)
    assert manager.timer.state == "RUNNING" and manager.timer.remaining_ms == 6 * 60_000
    assert manager.timer.total_ms == 7 * 60_000
    assert manager.tasks.get_step(first["id"])["duration_min"] == 7
    manager.timer_pause()
    assert manager.add_time(5) and manager.timer.state == "PAUSED" and manager.timer.remaining_ms == 11 * 60_000


def test_add_time_after_the_time_ran_out_brings_the_step_back(manager) -> None:  # type: ignore[no-untyped-def]
    tid = manager.commit_plan(_plan(), "shed")["task_id"]
    first, second, _ = manager.tasks.get_task(tid)["steps"]
    manager.timer_start()
    manager._clock["t"] += 121
    assert manager.tick() and manager.ui_state() == "STEP_DONE"  # time ran out: ticked off
    assert manager.add_time(5)
    assert manager.active_step()["id"] == first["id"] and manager.ui_state() != "STEP_DONE"
    assert manager.timer.state == "RUNNING" and manager.timer.remaining_ms == 5 * 60_000
    assert manager.tasks.get_step(second["id"])["status"] == "PENDING"
    assert manager.ack["text"].startswith("+5 min: Open the shed door")


def test_add_time_to_the_last_step_reopens_the_task(manager) -> None:  # type: ignore[no-untyped-def]
    tid = manager.commit_plan(_plan(), "shed")["task_id"]
    for _ in range(3):
        manager.complete_step()
    assert manager.add_time(5)
    assert manager.tasks.get_task(tid)["status"] == "ACTIVE" and manager.timer.remaining_ms == 5 * 60_000


def test_add_time_route(tmp_path) -> None:  # type: ignore[no-untyped-def]
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"))
    with TestClient(create_app(s)) as c:
        assert c.post("/api/v1/timer/add").status_code == 409  # nothing on the timer
        m = c.app.state.services.manager  # type: ignore[attr-defined]
        m.commit_plan(_plan(), "shed")
        st = c.post("/api/v1/timer/add?minutes=5").json()
        assert st["timer"]["remaining_ms"] == 7 * 60_000
        assert c.post("/api/v1/timer/add?minutes=0").status_code == 422
