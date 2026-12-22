import { Check, Cpu, Download, Loader2, RefreshCw, Sparkles } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import { updatesApi } from "../api/updates";
import type { UpdateInfo } from "../api/updates";
import { Button } from "./ui/button";
import { Card, CardTitle } from "./ui/primitives";
import { Checkbox } from "./ui/controls";

/* Settings > Updates & help (ADR-056): this version, the newest one with its notes, and the two choices - look for
   updates (on by default) and install them by themselves (off until the user says yes). Installs wait for a quiet
   moment: no recording, focus timer or transcription. After an app update the board's firmware is offered too. */

const busyStates = new Set(["CHECKING", "DOWNLOADING", "INSTALLING"]);

function when(ts: number | null) {
  if (!ts) return "not yet";
  const d = new Date(ts * 1000);
  return d.toLocaleString(undefined, { weekday: "short", hour: "2-digit", minute: "2-digit" });
}

export function UpdatesCard() {
  const [u, setU] = useState<UpdateInfo | null>(null);
  const [err, setErr] = useState("");
  const load = useCallback(() => { void updatesApi.status().then(setU).catch(() => undefined); }, []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { // follow a check, download or install while it runs
    if (!u || !(busyStates.has(u.state) || u.install_requested)) return;
    const t = window.setInterval(load, 1500);
    return () => window.clearInterval(t);
  }, [u, load]);
  const act = async (f: () => Promise<UpdateInfo>) => {
    setErr("");
    try { setU(await f()); } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
  };
  if (!u) return <Card aria-label="Updates"><CardTitle>Updates</CardTitle><p className="text-sm text-muted">Loading…</p></Card>;

  const status = u.state === "CHECKING" ? "Looking for updates…"
    : u.state === "DOWNLOADING" ? `Downloading ${u.latest?.version} (${Math.round(u.progress * 100)} %)…`
    : u.state === "INSTALLING" ? "Installing - Pipsphere restarts in a moment."
    : u.state === "READY" ? `Pipsphere ${u.latest?.version} is downloaded and checked.`
    : u.available ? `Pipsphere ${u.latest?.version} is available.`
    : u.state === "UP_TO_DATE" ? "Pipsphere is up to date." : u.state === "ERROR" ? "" : "";
  return (
    <Card aria-label="Updates">
      <CardTitle aside={<Button size="sm" onClick={() => void act(updatesApi.check)} disabled={busyStates.has(u.state)}>
        {u.state === "CHECKING" ? <Loader2 size={16} className="animate-spin" aria-hidden /> : <RefreshCw size={16} aria-hidden />} Check now</Button>}>
        Updates</CardTitle>
      {u.just_updated && (
        <div role="status" className="mb-3 flex flex-wrap items-center gap-2 rounded-xl bg-ok-soft p-3 text-sm">
          <Sparkles size={18} className="text-ok" aria-hidden />
          <span className="flex-1">Pipsphere was updated from {u.just_updated.from} to {u.just_updated.to}.</span>
          <Button size="sm" variant="ghost" onClick={() => void act(updatesApi.dismiss)}>OK</Button>
        </div>)}
      <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5 text-sm">
        <dt className="text-muted">This version</dt><dd className="tabular">{u.current}</dd>
        <dt className="text-muted">Last looked</dt><dd>{when(u.last_check)}</dd>
      </dl>
      {status && <p role="status" className="mt-3 text-sm font-semibold">{status}</p>}
      {u.state === "ERROR" && u.error && <p role="alert" className="mt-3 text-sm text-danger">{u.error}</p>}
      {u.available && u.latest && (
        <div className="mt-3 rounded-xl bg-paper-2 p-3 text-sm">
          <p className="font-semibold">What's new in {u.latest.version}{u.latest.published ? ` (${u.latest.published})` : ""}</p>
          <p className="mt-1 max-h-40 overflow-auto whitespace-pre-line text-ink-2">{u.latest.notes || "No notes for this release."}</p>
          {u.can_install ? (
            <Button variant="secondary" size="sm" className="mt-3" disabled={u.install_requested || busyStates.has(u.state)}
              onClick={() => void act(updatesApi.install)}><Download size={16} aria-hidden /> Update now</Button>
          ) : <p className="mt-2 text-xs text-muted">This copy runs from the source folder: update it with git.</p>}
          {u.install_requested && u.waiting_for.length > 0 && (
            <p className="mt-2 text-xs text-muted">Waiting for a quiet moment: {u.waiting_for.join(", ")}.</p>)}
        </div>)}
      {!u.asked && (
        <div className="mt-3 rounded-xl border border-line p-3 text-sm">
          <p className="font-semibold">Install updates by themselves?</p>
          <p className="mt-1 text-muted">Pipsphere downloads a new version, checks it, and installs it when nothing is going on - never
            during a recording, a focus session or a transcription. Your data stays as it is.</p>
          <div className="mt-2 flex gap-2">
            <Button size="sm" variant="secondary" onClick={() => void act(() => updatesApi.setPrefs({ auto: true }))}>Yes, keep Pipsphere up to date</Button>
            <Button size="sm" variant="ghost" onClick={() => void act(() => updatesApi.setPrefs({ auto: false }))}>Ask me first</Button>
          </div>
        </div>)}
      <div className="mt-4 space-y-2 border-t border-line pt-3 text-sm">
        <label className="flex items-center gap-2">
          <Checkbox checked={u.check}
            onChange={(checked: boolean) => void act(() => updatesApi.setPrefs({ check: checked }))} />
          Check for updates</label>
        <label className="flex items-center gap-2">
          <Checkbox checked={u.auto} disabled={!u.check}
            onChange={(checked: boolean) => void act(() => updatesApi.setPrefs({ auto: checked }))} />
          Install updates automatically</label>
        <p className="text-xs text-muted">Updates come from Pipsphere's GitHub releases over HTTPS and are installed only if Pipsphere's
          signature and checksum match.</p>
      </div>
      {u.firmware.offer && (
        <div className="mt-3 flex flex-wrap items-center gap-2 rounded-xl bg-accent-soft p-3 text-sm">
          <Cpu size={18} aria-hidden />
          <span className="flex-1">This app brings PIP firmware {u.firmware.bundled}; your PIP board has {u.firmware.device}.</span>
          <Button size="sm" variant="secondary" disabled={u.firmware.busy}
            onClick={() => void act(async () => { await api.updateFirmware("build"); return updatesApi.status(); })}>
            {u.firmware.busy ? <Loader2 size={16} className="animate-spin" aria-hidden /> : <Check size={16} aria-hidden />} Update PIP</Button>
        </div>)}
      {err && <p role="alert" className="mt-2 text-sm text-danger">{err}</p>}
    </Card>
  );
}
