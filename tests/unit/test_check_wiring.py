"""tools/check_wiring.py: the TypeScript reader finds paths, query names and body fields, and the checks pass."""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

w = importlib.import_module("check_wiring")


def test_url_paths_params_queries_and_ternaries() -> None:
    assert w.url_paths('`/tasks/${id}/park`') == [("/tasks/{}/park", set())]
    assert w.url_paths('`/calendar?start=${start}&days=${days}${others ? "&others=true" : ""}`') == [
        ("/calendar", {"start", "days", "others"})]
    assert w.url_paths('resume ? "/recording/resume" : "/recording/pause"') == [
        ("/recording/resume", set()), ("/recording/pause", set())]
    assert w.url_paths('`/app/open-folder${meetingId ? `?mid=${meetingId}` : ""}`') == [("/app/open-folder", {"mid"})]
    assert w.url_paths('`${BASE}/meetings/${id}/audio`', "/api/v1") == [("/api/v1/meetings/{}/audio", set())]


def test_body_keys_follow_literals_spreads_and_param_types() -> None:
    decls = w.type_decls(["export type Ans = { text?: string; action?: string };"])
    keys = w.keys_of_expr("{ title, target_date, ...(steps ? { steps } : {}) }", {}, decls)
    assert keys and keys.names == {"title", "target_date", "steps"} and keys.dynamic
    nested = w.keys_of_type("{ title: string; steps?: { title: string; duration_min: number }[] }", decls)
    assert nested.names == {"title", "steps"}  # a nested object's keys are not the body's
    assert w.keys_of_expr("a", {"a": "Ans"}, decls).names == {"text", "action"}  # type: ignore[union-attr]
    assert w.keys_of_expr("undefined", {}, decls) is None


def test_ui_calls_reads_a_client_file(tmp_path: Path) -> None:
    f = tmp_path / "x.ts"
    f.write_text('const BASE = "/api/v1/review";\nexport const r = {\n'
                 '  save: (intentions: string[], note: string) => req<R>("POST", "/weekly", { intentions, note }),\n};\n',
                 encoding="utf-8")
    orig = w.ROOT
    w.ROOT = tmp_path
    try:
        (c,) = w.ui_calls([f])
    finally:
        w.ROOT = orig
    assert (c.method, c.path, c.body and c.body.names) == ("POST", "/api/v1/review/weekly", {"intentions", "note"})


def test_frames_and_ws_events_match() -> None:
    assert w.check_frames() == []
    assert w.check_ws() == []


def test_frames_mismatch_is_reported(tmp_path: Path, monkeypatch) -> None:
    hdr = tmp_path / "p.h"
    hdr.write_text("typedef enum {\n    PIP_HEARTBEAT = 0x00,\n    PIP_EXTRA = 0x30,\n} pip_type_t;\n", encoding="utf-8")
    py = tmp_path / "f.py"
    py.write_text("class FrameType(IntEnum):\n    HEARTBEAT = 0x01\n", encoding="utf-8")
    monkeypatch.setattr(w, "HEADER", hdr)
    monkeypatch.setattr(w, "FRAMES", py)
    fails = w.check_frames()
    assert any("EXTRA" in f for f in fails) and any("HEARTBEAT" in f for f in fails)
