"""REST: auto-update and error reports (ADR-056). Closed to connected apps' keys (not in access/apps.py's list).

  GET  /updates                status, prefs, the release found, the board's firmware offer
  PUT  /updates/settings       {check?, auto?}  ("auto" also records that the first-run question was answered)
  POST /updates/check          look now
  POST /updates/install        "Update now": download if needed, install at the next quiet moment
  POST /updates/dismiss        hide "PIP was updated"
  GET|PUT /reports/settings    crash reporting on/off + how many problems wait
  POST /reports/preview        build a scrubbed report and return every file as it would be sent
  POST /reports/{id}/send      post it to the developer's feedback server (ADR-078)
  POST /reports/{id}/save      write the zip, return the prefilled GitHub issue link
  POST /reports/reveal         show a saved report in Explorer / Finder
  DELETE /reports/problems     forget the problems crash reporting noted
"""
from __future__ import annotations

import asyncio
import subprocess
import sys
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .. import paths
from ..reports.report import SendFailed, build_idea, build_report, can_send, versions
from ..reports.scrub import Scrubber
from ..version import is_newer
from .routes_core import svc

router = APIRouter(prefix="/api/v1")


def firmware_offer(s: Any) -> dict[str, Any]:
    """The firmware bundled with this app vs. the one on the board: after an app update, offer the new one."""
    bundled = (s.firmware.sources().get("build") or {}).get("version")
    device = s.link.telemetry.get("fw_ver") if s.link.linked else None
    return {"bundled": bundled, "device": device, "linked": s.link.linked, "busy": s.firmware.busy,
            "offer": bool(bundled and device and is_newer(str(bundled), str(device)))}


@router.get("/updates")
def updates(req: Request) -> dict[str, Any]:
    s = svc(req)
    return {**s.updates.status(), "firmware": firmware_offer(s)}


class UpdatePrefsIn(BaseModel):
    check: bool | None = None
    auto: bool | None = None


@router.put("/updates/settings")
def update_settings(body: UpdatePrefsIn, req: Request) -> dict[str, Any]:
    s = svc(req)
    s.updates.set_prefs(check=body.check, auto=body.auto)
    s.db.log("INFO", "updates", f"update settings: check={s.updates.check_enabled()} auto={s.updates.auto_install()}")
    return updates(req)


@router.post("/updates/check")
async def update_check(req: Request) -> dict[str, Any]:
    s = svc(req)
    await asyncio.to_thread(s.updates.check)
    return updates(req)


@router.post("/updates/install")
def update_install(req: Request) -> dict[str, Any]:
    s = svc(req)
    s.updates.request_install()
    return updates(req)


@router.post("/updates/dismiss")
def update_dismiss(req: Request) -> dict[str, Any]:
    svc(req).updates.dismiss_updated()
    return updates(req)


# ---- error reports ----------------------------------------------------------------------------------------------
def _report_settings(s: Any) -> dict[str, Any]:
    return {"crash_reports": bool(s.settings.prefs().get("crash_reports")), "problems": len(s.problems.items()),
            "folder": str(s.reports.dir), "can_send": can_send(s.settings.pip_feedback_url)}


@router.get("/reports/settings")
def report_settings(req: Request) -> dict[str, Any]:
    return _report_settings(svc(req))


class ReportPrefsIn(BaseModel):
    crash_reports: bool


@router.put("/reports/settings")
def set_report_settings(body: ReportPrefsIn, req: Request) -> dict[str, Any]:
    s = svc(req)
    s.settings.save_prefs(crash_reports=body.crash_reports)
    return _report_settings(s)


@router.delete("/reports/problems")
def clear_problems(req: Request) -> dict[str, Any]:
    s = svc(req)
    s.problems.clear()
    return _report_settings(s)


class PreviewIn(BaseModel):
    note: str = Field(default="", max_length=4000)
    include_logs: bool = True
    kind: Literal["bug", "idea"] = "bug"


def _secrets(s: Any) -> list[str]:
    out: list[str] = []
    try:
        out.append(s.settings.api_key())
    except Exception:
        pass
    try:
        tok = s.settings.link_token()
        if tok:
            out.append(tok.hex())
    except Exception:
        pass
    try:
        rk = s.settings.relay_key()
        if rk:
            out.append(rk.hex())
    except Exception:
        pass
    return [x for x in out if x]


@router.post("/reports/preview")
async def report_preview(body: PreviewIn, req: Request) -> dict[str, Any]:
    s = svc(req)
    if body.kind == "idea":
        if not body.note.strip():
            raise HTTPException(422, "Write your idea first.")
        fw = firmware_offer(s)
        idea = await asyncio.to_thread(lambda: build_idea(
            Scrubber.for_pc(s.settings.pip_db_path, s.settings.prefs(), _secrets(s)),
            versions=versions(fw["device"], fw["bundled"], paths.FROZEN), note=body.note))
        return s.reports.keep(idea, body.note).preview()
    diag = None
    if s.link.linked:
        try:
            diag = await s.link.diagnostics(timeout=2.0)
        except Exception:
            diag = None
    fw = firmware_offer(s)
    facts = {"transport": s.link.transport_kind, "linked": s.link.linked, "planner": s.planner_mode,
             "speech_to_text": s.stt.status, "text_to_speech": s.tts.status, "meeting_model": s.meeting_stt_model(),
             "local_ai_model": s.local_ai_model(),
             "gpu_speech_pack": bool(s.gpu_pack.installed()), "update_state": s.updates.state}
    events = [dict(r) for r in s.db.query("SELECT ts_utc, level, category, message FROM event_log ORDER BY id DESC LIMIT 200")]

    def build() -> Any:
        scrub = Scrubber.for_pc(s.settings.pip_db_path, s.settings.prefs(), _secrets(s))
        return build_report(scrub, logs_dir=s.reports.dir.parent / "logs",
                            versions=versions(fw["device"], fw["bundled"], paths.FROZEN), facts=facts, device=diag,
                            events=events, problems=s.problems.items(), note=body.note, include_logs=body.include_logs)

    report = await asyncio.to_thread(build)
    s.reports.keep(report, body.note)
    return report.preview()


@router.post("/reports/{rid}/save")
def report_save(rid: str, req: Request) -> dict[str, Any]:
    s = svc(req)
    try:
        out = s.reports.save(rid)
    except KeyError:
        raise HTTPException(404, "That report is no longer here - make it again.") from None
    s.db.log("INFO", "reports", f"error report saved: {out['file_name']}")
    return {**out, **_report_settings(s)}


class SendIn(BaseModel):
    contact: str = Field(default="", max_length=200)


@router.post("/reports/{rid}/send")
def report_send(rid: str, body: SendIn, req: Request) -> dict[str, Any]:
    s = svc(req)
    try:
        r = s.reports.send(rid, s.settings.pip_feedback_url, body.contact)
    except KeyError:
        raise HTTPException(404, "That report is no longer here - make it again.") from None
    except SendFailed as e:
        raise HTTPException(502, str(e)) from None
    s.db.log("INFO", "reports", f"{r.kind} report sent to the developer")
    return _report_settings(s)


class RevealIn(BaseModel):
    file_name: str = Field(min_length=5, max_length=120)


@router.post("/reports/reveal")
def report_reveal(body: RevealIn, req: Request) -> dict[str, Any]:
    p = svc(req).reports.path_of(body.file_name)
    if p is None:
        raise HTTPException(404, "report not found")
    if sys.platform == "win32":
        subprocess.Popen(["explorer", f"/select,{p}"])  # noqa: S603, S607
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(p)])  # noqa: S603, S607
    return {"shown": sys.platform in ("win32", "darwin")}
