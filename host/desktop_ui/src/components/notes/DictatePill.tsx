import { Mic } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { type NoteRecording, notesApi } from "../../api/notes";
import { PC } from "../../lib/platform";

/* Dictate into the open page on the app's default microphone - PIP when it is the default and connected, else this
   PC's (the same recorder as the Notes "Record" button, ADR-054). Click to start, "Stop" to finish (or hold KEY on
   PIP): the PC transcribes it and the words are added to the end of this page as a paragraph. */

function clock(s: number): string {
  const t = Math.max(0, Math.floor(s));
  return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`;
}

export function DictatePill({ noteId, onWords, onError }: {
  noteId: string; onWords: (text: string) => void; onError: (m: string) => void;
}) {
  const [rec, setRec] = useState<NoteRecording>({ state: "idle", can_start: false, why: "" });
  const [busy, setBusy] = useState(false);
  const [now, setNow] = useState(() => Date.now());

  const load = useCallback(() => notesApi.recording().then(setRec).catch(() => undefined), []);
  useEffect(() => {
    void load();
    // note_recording events (api/live.tsx) carry each change; only a fresh "saved" for this page adds the words
    const on = (e: Event) => {
      const d = (e as CustomEvent<NoteRecording>).detail;
      if (d?.state === "saved" && d.into === noteId && d.text) onWords(d.text);
      if (d?.state === "empty" && d.into === noteId) onError("Nothing was heard, so nothing was added.");
      if (d?.state === "failed" && d.into === noteId) onError(`Couldn't write that down: ${d.error ?? "unknown error"}.`);
      void load();
    };
    window.addEventListener("pip-note-recording", on);
    const poll = window.setInterval(() => void load(), 5000); // PIP plugged in or out
    return () => { window.removeEventListener("pip-note-recording", on); window.clearInterval(poll); };
  }, [load, noteId, onWords, onError]);

  const mine = rec.into === noteId;
  const listening = rec.state === "recording" && mine;
  const writing = (rec.state === "transcribing" || rec.state === "tidying") && mine;
  useEffect(() => {
    if (!listening) return;
    const t = window.setInterval(() => setNow(Date.now()), 500);
    return () => window.clearInterval(t);
  }, [listening]);

  const act = async (fn: () => Promise<NoteRecording>) => {
    setBusy(true);
    try {
      setRec(await fn());
    } catch (e) {
      onError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
      void load();
    }
  };

  const where = rec.mic?.kind === "pip" ? "PIP's microphone" : rec.mic?.name || `this ${PC}'s microphone`;
  if (listening || writing) {
    const secs = listening && rec.started ? now / 1000 - rec.started : rec.seconds ?? 0;
    return (
      <div role="status" aria-label={listening ? `Listening on ${rec.source === "pip" ? "PIP" : `this ${PC}`}` : "Writing down what you said"}
        className="inline-flex h-11 items-center gap-3 rounded-full bg-accent pl-4 pr-1.5 text-sm font-semibold text-on-accent">
        {listening ? (
          <>
            <span aria-hidden className="h-2 w-2 animate-pulse rounded-full bg-danger" />
            <span>Listening on {rec.source === "pip" ? "PIP" : `this ${PC}`}</span>
            <span className="font-mono tabular">{clock(secs)}</span>
            <button type="button" disabled={busy} onClick={() => void act(notesApi.recordStop)}
              className="h-8 cursor-pointer rounded-full bg-on-accent/15 px-4 text-xs font-semibold hover:bg-on-accent/25">Stop</button>
          </>
        ) : (
          <span className="pr-4">Writing down what you said… {Math.round((rec.progress ?? 0) * 100)}%</span>
        )}
      </div>
    );
  }
  const other = rec.state === "recording" || rec.state === "transcribing" || rec.state === "tidying";
  const can = rec.can_start && !other;
  return (
    <span className="inline-flex flex-col gap-1">
      <button type="button" disabled={busy || !can} onClick={() => void act(() => notesApi.recordStart(noteId))}
        title={can ? `Records on ${where}` : other ? "A voice note is recording. Stop it first." : rec.why}
        className="inline-flex h-11 cursor-pointer items-center gap-2 self-start rounded-full border border-line-strong bg-surface px-4 text-sm font-semibold text-ink hover:bg-paper-2 disabled:cursor-not-allowed disabled:opacity-50">
        <Mic size={18} aria-hidden />Dictate into this page</button>
      {can ? <span className="px-1 text-xs text-muted">On {where}</span>
        : !other && rec.why ? <span className="px-1 text-xs text-muted">{rec.why}</span> : null}
    </span>
  );
}
