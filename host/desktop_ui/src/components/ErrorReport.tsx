import { Bug, Check, ExternalLink, FileText, FolderOpen, Loader2, ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { updatesApi } from "../api/updates";
import type { ReportPreview, ReportSaved, ReportSettings } from "../api/updates";
import { openErrorReport } from "../api/updates";
import { cn } from "../lib/utils";
import { Button } from "./ui/button";
import { Dialog } from "./ui/dialog";
import { Card, CardTitle, Textarea } from "./ui/primitives";
import { Checkbox } from "./ui/controls";
import { PC } from "../lib/platform";

/* Error reports (ADR-056): the user writes what happened, sees every file exactly as it would be sent (scrubbed on
   the PC), and only then saves the zip and opens a prefilled GitHub issue to attach it to. Nothing is sent by PIP. */

type Step = "write" | "review" | "saved";

export function ErrorReportDialog() {
  const [open, setOpen] = useState(false);
  const [step, setStep] = useState<Step>("write");
  const [note, setNote] = useState("");
  const [logs, setLogs] = useState(true);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [preview, setPreview] = useState<ReportPreview | null>(null);
  const [file, setFile] = useState("");
  const [saved, setSaved] = useState<ReportSaved | null>(null);

  useEffect(() => {
    const on = (e: Event) => {
      setNote(String((e as CustomEvent).detail || ""));
      setStep("write"); setPreview(null); setSaved(null); setErr(""); setOpen(true);
    };
    window.addEventListener("pip:error-report", on);
    return () => window.removeEventListener("pip:error-report", on);
  }, []);

  const build = async () => {
    setBusy(true); setErr("");
    try {
      const p = await updatesApi.preview(note, logs);
      setPreview(p); setFile(p.files.find((f) => f.name === "errors.txt")?.name ?? p.files[0]?.name ?? ""); setStep("review");
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  };
  const save = async (issue: boolean) => {
    if (!preview) return;
    setBusy(true); setErr("");
    try {
      const s = await updatesApi.save(preview.id);
      setSaved(s); setStep("saved");
      if (issue) window.open(s.issue_url, "_blank", "noopener");
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  };
  const shown = preview?.files.find((f) => f.name === file);

  return (
    <Dialog open={open} onOpenChange={setOpen} title="Send an error report"
      description={step === "write" ? "Tell us what happened. Next you'll see exactly what the report contains." : undefined}>
      {step === "write" && (
        <div className="space-y-3">
          <label htmlFor="report-note" className="text-sm font-semibold">What were you doing when it went wrong?</label>
          <Textarea id="report-note" rows={4} value={note} maxLength={4000} placeholder="e.g. I stopped a meeting and the summary never appeared"
            onChange={(e) => setNote(e.target.value)} />
          <label className="flex items-center gap-2 text-sm">
            <Checkbox checked={logs} onChange={(checked: boolean) => setLogs(checked)} />
            Include the end of Pipsphere's main log (helps most)</label>
          <p className="flex items-start gap-2 rounded-xl bg-paper-2 p-3 text-xs text-ink-2">
            <ShieldCheck size={18} className="mt-0.5 shrink-0 text-ok" aria-hidden />
            Before you see it, Pipsphere removes keys, passwords, names, your tasks, notes and meetings, transcripts, Wi-Fi names,
            IP and MAC addresses and folder names with your user name. Nothing is sent until you choose to.</p>
          {err && <p role="alert" className="text-sm text-danger">{err}</p>}
          <div className="flex justify-end">
            <Button variant="primary" onClick={() => void build()} disabled={busy}>
              {busy ? <Loader2 size={16} className="animate-spin" aria-hidden /> : <FileText size={16} aria-hidden />} Show what will be sent</Button>
          </div>
        </div>)}

      {step === "review" && preview && (
        <div className="space-y-3">
          <p className="text-sm text-muted">{preview.file_name} · {Math.max(1, Math.round(preview.size / 1024))} KB. This is everything in it.</p>
          <div role="tablist" aria-label="Files in the report" className="flex flex-wrap gap-1">
            {preview.files.map((f) => (
              <button key={f.name} type="button" role="tab" aria-selected={f.name === file} onClick={() => setFile(f.name)}
                className={cn("rounded-lg px-2.5 py-1 text-xs font-semibold", f.name === file ? "bg-accent-soft text-accent-ink" : "text-ink-2 hover:bg-paper-2")}>
                {f.name}</button>))}
          </div>
          <pre aria-label={`Contents of ${file}`} tabIndex={0}
            className="max-h-72 overflow-auto whitespace-pre rounded-xl bg-paper-2 p-3 text-xs leading-relaxed text-ink">{shown?.text}</pre>
          <p className="text-xs text-muted">GitHub issues are public: anyone can read the issue and the attached report.</p>
          {err && <p role="alert" className="text-sm text-danger">{err}</p>}
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="ghost" onClick={() => setStep("write")}>Back</Button>
            <Button onClick={() => void save(false)} disabled={busy}>Save the report only</Button>
            <Button variant="primary" onClick={() => void save(true)} disabled={busy}>
              <ExternalLink size={16} aria-hidden /> Save and open a GitHub issue</Button>
          </div>
        </div>)}

      {step === "saved" && saved && (
        <div className="space-y-3 text-sm">
          <p className="flex items-center gap-2 text-ok"><Check size={18} aria-hidden /> Saved: {saved.file_name}</p>
          <ol className="list-decimal space-y-1 pl-5 text-ink-2">
            <li>In the GitHub page that opened, attach <b>{saved.file_name}</b> (drag it into the text box).</li>
            <li>Press <b>Submit new issue</b>. That's when it is sent - not before.</li>
          </ol>
          <p className="break-all text-xs text-muted">{saved.path}</p>
          <div className="flex flex-wrap justify-end gap-2">
            <Button onClick={() => void updatesApi.reveal(saved.file_name)}><FolderOpen size={16} aria-hidden /> Show the file</Button>
            <Button onClick={() => window.open(saved.issue_url, "_blank", "noopener")}><ExternalLink size={16} aria-hidden /> Open the issue page</Button>
            <Button variant="primary" onClick={() => setOpen(false)}>Done</Button>
          </div>
        </div>)}
    </Dialog>
  );
}

/* Settings > Updates & help: the report button and crash reporting (opt-in, a list kept on this PC). */
export function ErrorReportCard() {
  const [r, setR] = useState<ReportSettings | null>(null);
  useEffect(() => { void updatesApi.reportSettings().then(setR).catch(() => undefined); }, []);
  return (
    <Card aria-label="Error reports">
      <CardTitle>Error reports</CardTitle>
      <p className="text-sm text-muted">Something not working? Send us a report. You see every word of it first, and it never
        contains your tasks, meetings, notes, names, keys or network details.</p>
      <Button variant="primary" size="sm" className="mt-3" onClick={() => openErrorReport()}><Bug size={16} aria-hidden /> Send error report</Button>
      {r && <div className="mt-4 border-t border-line pt-3">
        <label className="flex items-center gap-2 text-sm">
          <Checkbox checked={r.crash_reports}
            onChange={(checked: boolean) => void updatesApi.setReportSettings(checked).then(setR)} />
          Keep a list of problems for me to review and send</label>
        <p className="mt-1 text-xs text-muted">Off by default. Pipsphere only notes what went wrong, on this {PC}; nothing is sent unless you review it and choose to.</p>
        {r.problems > 0 && <div className="mt-2 flex flex-wrap items-center gap-2 text-sm">
          <span>{r.problems} problem{r.problems === 1 ? "" : "s"} noted.</span>
          <Button size="sm" onClick={() => openErrorReport()}>Review and send</Button>
          <Button size="sm" variant="ghost" onClick={() => void updatesApi.clearProblems().then(setR)}>Forget them</Button>
        </div>}
      </div>}
    </Card>
  );
}
