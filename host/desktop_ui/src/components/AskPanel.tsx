import { ArrowLeft, Check, Copy, Cpu, Folder, Loader2, MessagesSquare, RotateCcw, Sparkles, SpellCheck } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { AskCorrection, ChatLine, MeetingSource } from "../api/types";
import { copyText } from "../lib/copy";
import { Button } from "./ui/button";
import { useMentionMenu } from "./MentionMenu";
import { Textarea } from "./ui/primitives";
import { PC } from "../lib/platform";

/* A conversation about the meetings (every question searches all of them, ADR-053). It is kept as a chat under
   Recent and fills the page on its own: no meeting beside it. Each answer cites the meetings and times it used;
   a source opens that meeting there. Copy takes one answer, or the whole conversation. */

export type AskEngine = "local" | "kimi";

function sourceLabel(s: MeetingSource) {
  return s.at ? `${s.title} @ ${s.at}` : s.title;
}

function answerText(l: ChatLine) {
  const src = (l.sources ?? []).map(sourceLabel);
  return l.text + (src.length ? `\n\nSources: ${src.join("; ")}` : "");
}

export function conversationText(title: string, lines: ChatLine[]) {
  const out = [`Ask your meetings: ${title}`, ""];
  for (const l of lines) out.push(l.who === "you" ? `You: ${l.text}` : `Pipsphere: ${answerText(l)}`, "");
  return out.join("\n").trim() + "\n";
}

/** "Read “samm” as Sam · “conneticut” as connecticut": the typos the search read as something else (ADR-068). */
function Corrections({ items }: { items: AskCorrection[] }) {
  return (
    <p className="text-xs text-muted" aria-label="Spelling the search corrected">
      <SpellCheck size={14} aria-hidden className="mr-1 inline-block align-[-2px]" />
      Read {items.map((c, i) => (
        <span key={c.typed}>{i > 0 && " · "}“<s>{c.typed}</s>” as <span className="font-semibold text-ink">{c.used}</span></span>))}
      {" "}- not what you meant? Ask again with the right spelling, or type @ to pick a person or meeting.
    </p>
  );
}

/** "Still in “Orbit Monthly Review” from earlier in this chat": the meeting a question kept without naming it. */
function CarriedScope({ meetings }: { meetings: string[] }) {
  return (
    <p className="text-xs text-muted" aria-label="Meetings this answer kept to">
      Still in {meetings.map((m, i) => <span key={m}>{i > 0 && ", "}<span className="font-semibold text-ink">{m}</span></span>)}
      {" "}from earlier in this chat - ask about “all meetings” to search them all.
    </p>
  );
}

function engineName(e?: string) {
  return !e ? "" : e === "kimi" || !e.startsWith("local/") ? "Kimi" : `this ${PC}`;
}

function CopyButton({ text, label, title }: { text: string; label?: string; title: string }) {
  const [done, setDone] = useState(false);
  return (
    <Button size="sm" variant="ghost" aria-label={title} title={title} disabled={!text}
      onClick={async () => { if (await copyText(text)) { setDone(true); window.setTimeout(() => setDone(false), 1600); } }}>
      {done ? <Check size={15} aria-hidden /> : <Copy size={15} aria-hidden />}{label && <> {done ? "Copied" : label}</>}
    </Button>
  );
}

export function AskPanel({ title, lines, pending, error, busy, folder = "", only = "", onAsk, onNew, onBack, onOpen }: {
  title: string; lines: ChatLine[]; pending: { q: string; engine: AskEngine } | null; error: string; busy: boolean;
  folder?: string; only?: string;  // the folder every question keeps to, and its name
  onAsk: (q: string, engine: AskEngine) => void; onNew: () => void; onBack: () => void;
  onOpen: (meetingId: string, at?: number) => void;
}) {
  const [q, setQ] = useState("");
  const end = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const mention = useMentionMenu({ value: q, setValue: setQ, field: box, folder });
  const n = lines.length;
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [n, busy, error]);
  useEffect(() => { if (!busy) box.current?.focus(); }, [busy]);
  const send = (engine: AskEngine) => {
    const t = q.trim();
    if (t.length < 3 || busy) return;
    onAsk(t, engine);
    setQ("");
  };
  return (
    <section aria-label="Ask your meetings" className="flex h-[calc(100vh-40px)] min-h-[420px] flex-col rounded-2xl bg-surface shadow-card">
      <header className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-3">
        <Button size="sm" variant="ghost" onClick={onBack} title="Back to the meetings">
          <ArrowLeft size={16} aria-hidden /> Meetings</Button>
        <div className="min-w-0 flex-1">
          <h2 className="flex items-center gap-1.5 truncate text-lg font-extrabold" title={title}>
            <MessagesSquare size={20} aria-hidden className="shrink-0" /> <span className="truncate">{title}</span></h2>
          <p className="flex items-center gap-1 truncate text-xs text-muted">{only
            ? <><Folder size={13} aria-hidden className="shrink-0" /> Only {only === "No folder" ? "meetings in no folder" : <>meetings in <b className="text-ink">{only}</b></>}</>
            : "Across all your meetings"} · kept under Recent</p>
        </div>
        {n > 0 && <CopyButton text={conversationText(title, lines)} label="Copy conversation" title="Copy the whole conversation" />}
        {n > 0 && <Button size="sm" variant="ghost" disabled={busy} onClick={onNew} title="Start a new conversation (this one stays under Recent)">
          <RotateCcw size={15} aria-hidden /> New conversation</Button>}
      </header>

      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-4 py-4" aria-live="polite">
        {n === 0 && !pending && <p className="py-10 text-center text-sm text-muted">
          Ask anything about your meetings: who said what, what was decided, what is due.</p>}
        <ol className="space-y-4" aria-label="Conversation">
          {lines.map((l, i) => l.who === "you" ? (
            <li key={i} className="flex justify-end">
              <p className="max-w-[80%] whitespace-pre-line rounded-2xl rounded-br-md bg-accent-soft px-3.5 py-2 text-sm text-ink">{l.text}</p>
            </li>
          ) : (
            <li key={i} aria-label="Answer" className="max-w-[92%] space-y-2 rounded-2xl rounded-bl-md border border-line bg-surface px-4 py-3 text-sm">
              {(l.corrections?.length ?? 0) > 0 && <Corrections items={l.corrections!} />}
              {l.scope?.carried && l.scope.meetings.length > 0 && <CarriedScope meetings={l.scope.meetings} />}
              <p className="whitespace-pre-line leading-relaxed">{l.text}</p>
              {(l.sources?.length ?? 0) > 0 && <div className="space-y-1">
                <p className="text-xs font-semibold text-muted">Sources · open the meeting there</p>
                <div className="flex flex-wrap gap-1">{l.sources!.map((s, j) => (
                  <button key={j} type="button" className="rounded-full border border-line px-2 py-0.5 text-xs hover:bg-paper-2"
                    title={s.at ? `Open “${s.title}” at ${s.at}` : `Open “${s.title}”`} onClick={() => onOpen(s.meeting_id, s.start_s ?? undefined)}>
                    {sourceLabel(s)}</button>))}</div></div>}
              <div className="flex items-center justify-between gap-2">
                <p className="text-xs text-muted">{l.engine ? `Answered by ${engineName(l.engine)}.` : ""}</p>
                <CopyButton text={answerText(l)} title="Copy this answer" />
              </div>
            </li>))}
        </ol>
        {pending && <div className="space-y-2">
          <div className="flex justify-end">
            <p className="max-w-[80%] whitespace-pre-line rounded-2xl rounded-br-md bg-accent-soft px-3.5 py-2 text-sm text-ink">{pending.q}</p>
          </div>
          {error ? <p role="alert" className="max-w-[92%] rounded-2xl rounded-bl-md border border-danger-line bg-danger-soft px-4 py-3 text-sm text-danger">{error}</p>
            : <p className="flex items-center gap-2 text-sm text-muted"><Loader2 size={16} className="animate-spin" aria-hidden />
              {pending.engine === "kimi" ? "Kimi is reading the meetings…" : `Answering on this ${PC}… (up to a minute)`}</p>}
        </div>}
        <div ref={end} />
      </div>

      <footer className="border-t border-line p-3">
        <div className="flex items-end gap-2">
          <div className="relative min-w-0 flex-1">
            {mention.menu}
            <Textarea ref={box} rows={2} aria-label={n ? "Ask a follow-up question" : "Ask a question"} value={q} disabled={busy}
              placeholder={n ? "Ask a follow-up…  (@ for a person or meeting · Enter to send, Shift+Enter for a new line)"
                : "Ask about your meetings…  (@ for a person or meeting)"}
              className="min-h-[44px] w-full resize-none text-sm" {...mention.fieldProps}
              onChange={(e) => { setQ(e.target.value); mention.track(); }}
              onKeyDown={(e) => {
                if (mention.onKeyDown(e)) return;
                if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send("local"); }
              }} />
          </div>
          <div className="flex flex-col gap-1">
            <Button size="sm" variant="secondary" disabled={busy || q.trim().length < 3} onClick={() => send("local")} title={`Answer on this ${PC}`}>
              <Cpu size={14} aria-hidden /> Ask</Button>
            <Button size="sm" variant="ghost" disabled={busy || q.trim().length < 3} onClick={() => send("kimi")} title="Ask Kimi instead: it reads the relevant meetings whole (uses your AI budget)">
              <Sparkles size={14} aria-hidden /> Kimi</Button>
          </div>
        </div>
      </footer>
    </section>
  );
}
