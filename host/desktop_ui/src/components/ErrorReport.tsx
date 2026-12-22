import { Bug, Check, ExternalLink, FileText, FolderOpen, Lightbulb, Loader2, Send, ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { updatesApi } from "../api/updates";
import type { ReportKind, ReportPreview, ReportSaved, ReportSettings } from "../api/updates";
import { openErrorReport } from "../api/updates";
import { cn } from "../lib/utils";
import { Button } from "./ui/button";
import { Dialog } from "./ui/dialog";
import { Card, CardTitle, Input, Label, Textarea } from "./ui/primitives";
import { Checkbox } from "./ui/controls";
import { PC } from "../lib/platform";

/* Error reports (ADR-056): the user writes what happened, sees every file exactly as it would be sent (scrubbed on
   the PC), and only then sends it: to the developer's private Google Sheet, no account needed (ADR-078, when this version has an
   address for it), or as a zip attached by hand to a prefilled GitHub issue. An idea carries no logs. */

type Step = "write" | "review" | "saved" | "sent";

export function ErrorReportDialog() {
  const [open, setOpen] = useState(false);
  const [step, setStep] = useState<Step>("write");
  const [kind, setKind] = useState<ReportKind>("bug");
  const [canSend, setCanSend] = useState(false);
  const [contact, setContact] = useState("");
  const [note, setNote] = useState("");
  const [logs, setLogs] = useState(true);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [preview, setPreview] = useState<ReportPreview | null>(null);
  const [file, setFile] = useState("");
  const [saved, setSaved] = useState<ReportSaved | null>(null);

  useEffect(() => {
    const on = (e: Event) => {
      const d = (e as CustomEvent<{ note: string; kind: ReportKind }>).detail;
      setNote(d.note); setKind(d.kind); setContact("");
      void updatesApi.reportSettings().then((s) => setCanSend(s.can_send)).catch(() => setCanSend(false));
      setStep("write"); setPreview(null); setSaved(null); setErr(""); setOpen(true);
    };
    window.addEventListener("pip:error-report", on);
    return () => window.removeEventListener("pip:error-report", on);
  }, []);

  const build = async () => {
    setBusy(true); setErr("");
    try {
      const p = await updatesApi.preview(note, logs, kind);
      setPreview(p); setFile(p.files.find((f) => f.name === (kind === "idea" ? "note.txt" : "errors.txt"))?.name ?? p.files[0]?.name ?? ""); setStep("review");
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
  const send = async () => {
    if (!preview) return;
    setBusy(true); setErr("");
    try { await updatesApi.send(preview.id, contact); setStep("sent"); }
    catch (e) { setErr(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  };
  const idea = kind === "idea";
  const shown = preview?.files.find((f) => f.name === file);

  return (
    <Dialog open={open} onOpenChange={setOpen} title={idea ? "Suggest an idea" : "Send an error report"}
      description={step === "write" ? (idea ? "Next you'll see exactly what is shared."
        : "Tell us what happened. Next you'll see exactly what the report contains.") : undefined}>
      {step === "write" && (
        <div className="space-y-3">
          <label htmlFor="report-note" className="text-sm font-semibold">{idea ? "What would make Pipsphere better for you?" : "What were you doing when it went wrong?"}</label>
          <Textarea id="report-note" rows={4} value={note} maxLength={4000} placeholder={idea ? "e.g. I'd like to print a meeting summary" : "e.g. I stopped a meeting and the summary never appeared"}
            onChange={(e) => setNote(e.target.value)} />
          {!idea && <label className="flex items-center gap-2 text-sm">
            <Checkbox checked={logs} onChange={(checked: boolean) => setLogs(checked)} />
            Include the end of Pipsphere's main log (helps most)</label>}
          <p className="flex items-start gap-2 rounded-xl bg-paper-2 p-3 text-xs text-ink-2">
            <ShieldCheck size={18} className="mt-0.5 shrink-0 text-ok" aria-hidden />
            {idea ? "Only your words and the version numbers are included, no logs. " : ""}Before you see it, Pipsphere removes keys, passwords, names, your tasks, notes and meetings, transcripts, Wi-Fi names,
            IP and MAC addresses and folder names with your user name. Nothing is sent until you choose to.</p>
          {err && <p role="alert" className="text-sm text-danger">{err}</p>}
          <div className="flex justify-end">
            <Button variant="primary" onClick={() => void build()} disabled={busy || (idea && !note.trim())}>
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
          {canSend && <div><Label htmlFor="report-contact">E-mail for a reply <span className="normal-case text-muted">(optional)</span></Label>
            <Input id="report-contact" type="email" value={contact} maxLength={200} onChange={(e) => setContact(e.target.value)} />
            <p className="mt-1 text-xs text-muted">The developer gets this and the files above in a private Google Sheet. Nothing is published.</p></div>}
          <p className="text-xs text-muted">GitHub issues are public: anyone can read {idea ? "your idea there" : "the issue and the attached report"}.
            You need a GitHub account.</p>
          {err && <p role="alert" className="text-sm text-danger">{err}</p>}
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="ghost" onClick={() => setStep("write")}>Back</Button>
            {!idea && <Button onClick={() => void save(false)} disabled={busy}>Save the report only</Button>}
            <Button variant={canSend ? "secondary" : "primary"} onClick={() => void save(true)} disabled={busy}>
              <ExternalLink size={16} aria-hidden /> {idea ? "Open a GitHub issue" : "Save and open a GitHub issue"}</Button>
            {canSend && <Button variant="primary" onClick={() => void send()} disabled={busy}>
              {busy ? <Loader2 size={16} className="animate-spin" aria-hidden /> : <Send size={16} aria-hidden />} Send to the developer</Button>}
          </div>
        </div>)}

      {step === "sent" && (
        <div className="space-y-3 text-sm">
          <p role="status" className="flex items-center gap-2 text-ok"><Check size={18} aria-hidden /> Sent. Thank you!</p>
          <div className="flex justify-end"><Button variant="primary" onClick={() => setOpen(false)}>Done</Button></div>
        </div>)}

      {step === "saved" && saved && (
        <div className="space-y-3 text-sm">
          <p className="flex items-center gap-2 text-ok"><Check size={18} aria-hidden /> Saved: {saved.file_name}</p>
          <ol className="list-decimal space-y-1 pl-5 text-ink-2">
            {!idea && <li>In the GitHub page that opened, attach <b>{saved.file_name}</b> (drag it into the text box).</li>}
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
      <CardTitle>Problems and ideas</CardTitle>
      <p className="text-sm text-muted">Something not working, or an idea to make it better? Tell us. You see every word first, and it never
        contains your tasks, meetings, notes, names, keys or network details.</p>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button variant="primary" size="sm" onClick={() => openErrorReport()}><Bug size={16} aria-hidden /> Send error report</Button>
        <Button size="sm" onClick={() => openErrorReport("", "idea")}><Lightbulb size={16} aria-hidden /> Suggest an idea</Button>
      </div>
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
