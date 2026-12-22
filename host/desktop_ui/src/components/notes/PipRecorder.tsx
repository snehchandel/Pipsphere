import { ChevronDown, Square, Upload } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { type NoteRecording, notesApi } from "../../api/notes";
import { Button } from "../ui/button";
import { PC } from "../../lib/platform";

/* The Notes "Record" button: a long voice note on the app's default microphone (ADR-054) - PIP when it is connected
   and the default (Meetings > New recording sets it), else this PC's. No time limit until Stop (or a KEY hold on
   PIP); the PC then transcribes it and tidies it into a page, which opens. The arrow beside it offers "Upload audio": the same with an
   audio file (wav, mp3, m4a...) and puts a summary of it on top of the page. */

function clock(s: number): string {
  const t = Math.max(0, Math.floor(s));
  const h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), sec = t % 60;
  return `${h ? `${h}:${String(m).padStart(2, "0")}` : m}:${String(sec).padStart(2, "0")}`;
}

export function PipRecorder({ onOpen, folderId }: { onOpen: (id: string) => void; folderId?: string | null }) {
  const [rec, setRec] = useState<NoteRecording>({ state: "idle", can_start: false, why: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [now, setNow] = useState(() => Date.now());
  const mine = useRef(false); // started here: open the page when it is saved
  const fileInput = useRef<HTMLInputElement>(null);
  const [menu, setMenu] = useState(false);
  const menuBox = useRef<HTMLDivElement>(null);
  useEffect(() => { // the arrow's menu closes on a click outside it or Esc
    if (!menu) return;
    const out = (e: PointerEvent) => { if (!menuBox.current?.contains(e.target as Node)) setMenu(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setMenu(false); };
    window.addEventListener("pointerdown", out);
    window.addEventListener("keydown", esc);
    return () => { window.removeEventListener("pointerdown", out); window.removeEventListener("keydown", esc); };
  }, [menu]);

  const load = useCallback(() => notesApi.recording().then(setRec).catch(() => undefined), []);
  useEffect(() => {
    void load();
    // note_recording events (api/live.tsx) carry the new state; the status call adds can_start / why
    const on = () => void load();
    window.addEventListener("pip-note-recording", on);
    const poll = window.setInterval(on, 5000); // PIP plugged in or out, firmware updated
    return () => { window.removeEventListener("pip-note-recording", on); window.clearInterval(poll); };
  }, [load]);
  useEffect(() => {
    if (rec.state !== "recording") return;
    const t = window.setInterval(() => setNow(Date.now()), 500);
    return () => window.clearInterval(t);
  }, [rec.state]);
  useEffect(() => {
    if (rec.state === "saved" && rec.note_id && mine.current) {
      mine.current = false;
      onOpen(rec.note_id);
    }
  }, [rec.state, rec.note_id, onOpen]);

  const act = async (fn: () => Promise<NoteRecording>, starting: boolean) => {
    setBusy(true);
    setError("");
    try {
      setRec(await fn());
      if (starting) mine.current = true;
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
      void load();
    }
  };

  const upload = (file: File | undefined) => {
    if (fileInput.current) fileInput.current.value = ""; // the same file can be picked again
    if (file) void act(() => notesApi.importAudio(file, folderId), true);
  };
  const working = rec.state === "transcribing" || rec.state === "tidying" || rec.state === "summarizing";
  const uploaded = rec.source === "upload";
  const secs = rec.state === "recording" && rec.started ? now / 1000 - rec.started : rec.seconds ?? 0;
  const pct = Math.round((rec.progress ?? 0) * 100);
  const where = rec.mic?.kind === "pip" ? "PIP's microphone" : rec.mic?.name || `this ${PC}'s microphone`;
  return (
    <div className="space-y-1.5 text-sm">
      {rec.state === "recording" ? (
        <Button className="h-11 w-full rounded-row border-danger-line text-danger" disabled={busy}
          aria-label={`Stop recording (${clock(secs)})`} onClick={() => void act(notesApi.recordStop, false)}>
          <span className="h-2.5 w-2.5 animate-pulse rounded-full bg-danger" aria-hidden />
          <span role="status" className="tabular">{clock(secs)}</span>
          <Square size={15} aria-hidden className="ml-1" />Stop</Button>
      ) : working ? (
        <p role="status" className="px-1 text-ink-2">
          {rec.state === "transcribing" ? (uploaded ? "Writing down the recording" : "Writing down what you said")
            : rec.state === "summarizing" ? "Summarising" : "Tidying the note"}… {pct}%
          <span className="block truncate text-xs text-muted">
            {uploaded ? `${rec.name || "Audio file"} · ${clock(rec.seconds ?? 0)}` : `${clock(rec.seconds ?? 0)} recorded`}. The page opens when it's ready.</span>
        </p>
      ) : (
        <>
          {/* one control: Record, and beside it an arrow for the other way in (an audio file) */}
          <div ref={menuBox} className="relative flex">
            <Button className="h-11 min-w-0 flex-1 rounded-l-row rounded-r-none" disabled={busy || !rec.can_start}
              title={rec.can_start ? `Records on ${where}` : rec.why} onClick={() => void act(notesApi.recordStart, true)}>
              <span className="h-3 w-3 rounded-full bg-danger" aria-hidden />{busy ? "Working…" : "Record"}</Button>
            <Button className="h-11 w-10 rounded-l-none rounded-r-row border-l-0 px-0" disabled={busy} aria-haspopup="menu"
              aria-expanded={menu} aria-label="More ways to make a voice note" title="Upload audio instead"
              onClick={() => setMenu((v) => !v)}><ChevronDown size={18} aria-hidden className={menu ? "rotate-180 transition-transform" : "transition-transform"} /></Button>
            {menu && (
              <div role="menu" aria-label="More ways to make a voice note"
                className="absolute inset-x-0 top-12 z-40 rounded-row bg-surface p-1 shadow-raised ring-1 ring-line">
                <button type="button" role="menuitem" onClick={() => { setMenu(false); fileInput.current?.click(); }}
                  className="flex w-full items-start gap-2.5 rounded-row px-2.5 py-2 text-left hover:bg-paper-2">
                  <Upload size={18} aria-hidden className="mt-0.5 shrink-0 text-ink-2" />
                  <span><span className="block text-sm font-semibold text-ink">Upload audio</span>
                    <span className="block text-xs text-muted">Transcribed on this {PC}, with a summary</span></span></button>
              </div>)}
          </div>
          {!rec.can_start && rec.why && <p className="px-1 text-xs text-muted">{rec.why}</p>}
          <input ref={fileInput} type="file" accept="audio/*,.wav,.mp3,.m4a,.aac,.ogg,.opus,.flac,.webm,.mp4" className="hidden"
            aria-label="Audio file to make a note from" onChange={(e) => upload(e.target.files?.[0])} />
          {/* a dictation's outcome shows on its page (DictatePill), not here */}
          {!rec.into && rec.state === "saved" && rec.note_id && (
            <button type="button" className="px-1 text-xs font-semibold text-accent-ink hover:underline" onClick={() => onOpen(rec.note_id!)}>
              Saved: {rec.title || "your note"}</button>
          )}
          {rec.state === "saved" && uploaded && rec.engine_note?.includes("no summary") && (
            <p className="px-1 text-xs text-muted">Made without a summary: the local AI {rec.engine_note.includes("off") ? "is off for voice notes" : "wasn't available"}.</p>)}
          {rec.state === "empty" && <p className="px-1 text-xs text-muted">{uploaded ? "No speech was found in that file" : "Nothing was said"}, so no page was made.</p>}
          {rec.state === "failed" && <p className="px-1 text-xs text-danger">Couldn't make the note: {rec.error}. The {uploaded ? "audio" : "recording"} is kept and tried again at the next start.</p>}
        </>
      )}
      {error && <p role="alert" className="px-1 text-xs text-danger">{error}</p>}
    </div>
  );
}
