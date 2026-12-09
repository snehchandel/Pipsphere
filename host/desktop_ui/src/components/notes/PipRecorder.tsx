import { Mic, Square } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { type NoteRecording, notesApi } from "../../api/notes";
import { Button } from "../ui/button";

/* A long voice note on PIP's own microphone, started and stopped here (ADR-054): PIP records with no time limit
   until Stop (or a KEY hold on PIP); the PC then transcribes it and tidies it into a page, which opens. */

function clock(s: number): string {
  const t = Math.max(0, Math.floor(s));
  const h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), sec = t % 60;
  return `${h ? `${h}:${String(m).padStart(2, "0")}` : m}:${String(sec).padStart(2, "0")}`;
}

export function PipRecorder({ onOpen }: { onOpen: (id: string) => void }) {
  const [rec, setRec] = useState<NoteRecording>({ state: "idle", can_start: false, why: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [now, setNow] = useState(() => Date.now());
  const mine = useRef(false); // started here: open the page when it is saved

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

  const secs = rec.state === "recording" && rec.started ? now / 1000 - rec.started : rec.seconds ?? 0;
  const pct = Math.round((rec.progress ?? 0) * 100);
  return (
    <section aria-label="Record on PIP" className="rounded-[10px] bg-paper-2 p-3 text-sm">
      {rec.state === "recording" ? (
        <div className="flex items-center gap-2">
          <span className="h-2.5 w-2.5 animate-pulse rounded-full bg-danger" aria-hidden />
          <span className="flex-1 font-semibold text-ink" role="status">Recording on PIP · {clock(secs)}</span>
          <Button size="sm" variant="primary" disabled={busy} onClick={() => void act(notesApi.recordStop, false)}>
            <Square size={13} aria-hidden />Stop</Button>
        </div>
      ) : rec.state === "transcribing" || rec.state === "tidying" ? (
        <p role="status" className="text-ink-2">
          {rec.state === "transcribing" ? "Writing down what you said" : "Tidying the note"}… {pct}%
          <span className="block text-xs text-muted">{clock(rec.seconds ?? 0)} recorded. The page opens when it's ready.</span>
        </p>
      ) : (
        <>
          <Button size="sm" className="w-full" disabled={busy || !rec.can_start} onClick={() => void act(notesApi.recordStart, true)}>
            <Mic size={14} aria-hidden />Record on PIP</Button>
          <p className="mt-1.5 text-xs text-muted">
            {rec.can_start ? "PIP's microphone, no time limit. Stop here or hold KEY on PIP." : rec.why}
          </p>
          {rec.state === "saved" && rec.note_id && (
            <button type="button" className="mt-1 text-xs font-semibold text-accent-ink hover:underline" onClick={() => onOpen(rec.note_id!)}>
              Saved: {rec.title || "your note"}</button>
          )}
          {rec.state === "empty" && <p className="mt-1 text-xs text-muted">Nothing was said, so no page was made.</p>}
          {rec.state === "failed" && <p className="mt-1 text-xs text-danger">Couldn't make the note: {rec.error}. The recording is kept and tried again at the next start.</p>}
        </>
      )}
      {error && <p role="alert" className="mt-1.5 text-xs text-danger">{error}</p>}
    </section>
  );
}
