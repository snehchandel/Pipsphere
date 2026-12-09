"""SQLite: WAL, FK cascade, idempotent migrations, transactional rollback, redaction, pruning."""
from __future__ import annotations

import sqlite3

import pytest
from service.storage.db import EVENT_LOG_MAX, Database
from service.storage.db import MIGRATIONS as MIGRATIONS_DIR
from service.storage.repo_tasks import TaskRepo

STEPS = [{"title": "Open doc", "duration_min": 2, "is_starter": True}, {"title": "Write", "duration_min": 10},
         {"title": "Edit", "duration_min": 10}]


def test_wal_and_migrations_idempotent(tmp_path) -> None:  # type: ignore[no-untyped-def]
    path = str(tmp_path / "p.db")
    db = Database(path)
    assert db.one("PRAGMA journal_mode")[0] == "wal"
    assert db.migrate() == []  # second run applies nothing
    db.close()
    db2 = Database(path)
    assert [r[0] for r in db2.query("SELECT version FROM schema_migrations ORDER BY version")] == sorted(int(p.name[:3]) for p in MIGRATIONS_DIR.glob("*.sql"))
    db2.close()


def test_two_migrations_with_one_number_are_refused(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Versions are keyed by number: a second 019_*.sql would be skipped on every PC without a word (audit)."""
    import service.storage.db as dbmod
    (tmp_path / "001_a.sql").write_text("CREATE TABLE a(x INTEGER)", encoding="utf-8")
    (tmp_path / "002_b.sql").write_text("CREATE TABLE b(x INTEGER)", encoding="utf-8")
    (tmp_path / "002_c.sql").write_text("CREATE TABLE c(x INTEGER)", encoding="utf-8")
    monkeypatch.setattr(dbmod, "MIGRATIONS", tmp_path)
    with pytest.raises(RuntimeError, match="share the number"):
        Database(":memory:")


def test_every_migration_applies_on_top_of_each_earlier_version(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """An old PC's database (stopped at any version, with rows in it) takes the rest of the migrations."""
    import shutil

    import service.storage.db as dbmod
    files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    for k in range(1, len(files)):
        part = tmp_path / f"m{k}"
        part.mkdir()
        for f in files[:k]:
            shutil.copy(f, part / f.name)
        monkeypatch.setattr(dbmod, "MIGRATIONS", part)
        path = str(tmp_path / f"db{k}.db")
        db = Database(path)
        with db.tx() as c:  # rows the next migrations must keep (only the columns migration 001 had)
            c.execute("INSERT INTO tasks(id,title,status,target_date,timezone,created_at,updated_at) "
                      "VALUES ('t1','Water the plants','SCHEDULED','2026-01-05','UTC','x','x')")
            c.execute("INSERT INTO steps(id,task_id,position,title,duration_min,remaining_sec,status) "
                      "VALUES ('s1','t1',0,'Fill the can',5,300,'PENDING')")
        db.close()
        monkeypatch.setattr(dbmod, "MIGRATIONS", MIGRATIONS_DIR)
        db = Database(path)
        assert db.one("SELECT COUNT(*) FROM tasks")[0] == 1
        assert db.one("SELECT MAX(version) FROM schema_migrations")[0] == int(files[-1].name[:3])
        db.close()


def test_fk_cascade_deletes_steps() -> None:
    db = Database(":memory:")
    repo = TaskRepo(db)
    tid = repo.create_task("T", STEPS, "2026-11-23", "America/Toronto")
    assert len(repo.steps(tid)) == 3
    repo.delete_task(tid)
    assert db.query("SELECT * FROM steps") == []


def test_check_constraints_reject_bad_data() -> None:
    db = Database(":memory:")
    with pytest.raises(sqlite3.IntegrityError):
        with db.tx() as c:
            c.execute("INSERT INTO tasks(id,title,status,target_date,timezone,created_at,updated_at) "
                      "VALUES ('x','t','WEIRD','d','tz','n','n')")


def test_transaction_rolls_back_on_error() -> None:
    db = Database(":memory:")
    repo = TaskRepo(db)
    with pytest.raises(RuntimeError):
        with db.tx() as c:
            c.execute("INSERT INTO parked_tasks(id,title,status,created_at) VALUES ('p1','x','PARKED','n')")
            raise RuntimeError("boom")
    assert repo.parked() == []


def test_split_preserves_order_and_total() -> None:
    db = Database(":memory:")
    repo = TaskRepo(db)
    tid = repo.create_task("T", STEPS, "2026-11-23", "America/Toronto")
    s = repo.steps(tid)
    repo.split_step(s[1]["id"], 300, 300)
    titles = [x["title"] for x in repo.steps(tid)]
    assert titles == ["Open doc", "Write (first half)", "Write (second half)", "Edit"]
    with pytest.raises(ValueError):
        repo.reorder_steps(tid, [s[0]["id"]])


def test_event_log_redacts_and_prunes() -> None:
    db = Database(":memory:")
    db.log("INFO", "voice", "key sk-abcdefghijklmnop used", {"transcript": "my secret plans", "n": 1})
    row = db.one("SELECT message, meta_json FROM event_log")
    assert "sk-abc" not in row["message"] and "secret plans" not in row["meta_json"]
    for i in range(EVENT_LOG_MAX + 25):
        db.log("INFO", "t", f"m{i}")
    assert db.one("SELECT COUNT(*) FROM event_log")[0] <= EVENT_LOG_MAX + 1


def test_device_event_ingest_is_idempotent() -> None:
    from service.storage.repo_alarms import DeviceRepo
    repo = DeviceRepo(Database(":memory:"))
    assert repo.record_device_event(7, 1, "STEP_COMPLETE", "s", 0, 0) is True
    assert repo.record_device_event(7, 1, "STEP_COMPLETE", "s", 0, 0) is False
    assert repo.record_device_event(8, 1, "STEP_COMPLETE", "s", 0, 0) is True  # new boot, same seq
