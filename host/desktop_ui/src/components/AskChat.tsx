import { ArrowUp, Loader2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { ChatLine } from "../api/types";
import { openChat } from "../lib/chats";
import { PipMark } from "./PipMark";
import { PC } from "../lib/platform";

/* One Ask PIP conversation (the floating Ask PIP panel and the page of a chat kept under Recent share it). The first
   answer saves the chat (host chats.py, kind "ask"), and every question after it continues the same chat. */

const PROMPTS = ["What's on my plate today?", "What's coming up?", "What should I focus on?"];
type Engine = "local" | "kimi";

export function AskChat({ chatId, initial = [], onSaved, big = false }: {
  chatId: string | null; initial?: ChatLine[]; onSaved?: (id: string, title: string) => void; big?: boolean;
}) {
  const [id, setId] = useState(chatId);
  const [lines, setLines] = useState<ChatLine[]>(initial);
  const [pending, setPending] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [q, setQ] = useState("");
  const [engine, setEngine] = useState<Engine>("local");
  const end = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLInputElement>(null);
  useEffect(() => { end.current?.scrollIntoView({ block: "nearest", behavior: "smooth" }); }, [lines.length, pending, busy]);
  useEffect(() => { if (!busy) box.current?.focus(); }, [busy]);

  const ask = async (text: string) => {
    const message = text.trim();
    if (message.length < 3 || busy) return;
    setPending(message);
    setQ("");
    setBusy(true);
    setErr("");
    try {
      const r = await api.askDay(message, engine, id);
      setLines((l) => [...l, { who: "you", text: message }, { who: "pip", text: r.answer, engine: r.engine }]);
      setPending("");
      if (r.chat_id && r.chat_id !== id) {
        setId(r.chat_id);
        openChat(r.chat_id);
        onSaved?.(r.chat_id, message);
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Couldn't answer that. Try again.");
    } finally {
      setBusy(false);
    }
  };

  const text = big ? "text-lg" : "text-sm";
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {lines.length === 0 && !pending && !busy ? (
        <div className="flex flex-1 flex-col justify-center overflow-y-auto px-1 py-4">
          <span className="grid h-24 w-24 place-items-center rounded-full bg-accent text-on-accent">
            <PipMark size={64} ink="var(--color-on-accent)" face="var(--color-accent)" /></span>
          <h3 className="mt-5 text-2xl font-bold text-ink">What do you need?</h3>
          <ul className="mt-5 divide-y divide-line border-y border-line">
            {PROMPTS.map((p) => (
              <li key={p}><button type="button" onClick={() => void ask(p)}
                className="flex w-full cursor-pointer items-center justify-between py-3 text-left text-sm text-ink hover:text-ink-2">
                {p}<ArrowUp size={16} aria-hidden className="rotate-45 text-muted" /></button></li>))}
          </ul>
        </div>
      ) : (
        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto py-2 pr-1" aria-live="polite">
          <ol className="space-y-4" aria-label="Conversation">
            {lines.map((l, i) => l.who === "you" ? (
              <li key={i} className={cn2("ml-8 text-right font-semibold text-ink", text)}>{l.text}</li>
            ) : (
              <li key={i}>
                <p className={cn2("whitespace-pre-line leading-relaxed text-ink", text)}>{l.text}</p>
                {l.engine && <p className="mt-1 text-xs text-muted">{l.engine === "kimi" ? "Answered by Kimi" : `Answered on this ${PC}`}</p>}
              </li>))}
          </ol>
          {pending && <p className={cn2("ml-8 text-right font-semibold text-ink", text)}>{pending}</p>}
          {busy && <p className="flex items-center gap-2 text-sm text-muted"><Loader2 size={18} className="animate-spin" aria-hidden />
            {engine === "kimi" ? "Kimi is answering…" : `Answering on this ${PC}…`}</p>}
          {err && <p role="alert" className="text-sm text-danger">{err}</p>}
          <div ref={end} />
        </div>
      )}
      <form className="mt-3 flex items-center gap-2 rounded-row bg-paper-2 py-1.5 pl-4 pr-1.5"
        onSubmit={(e) => { e.preventDefault(); void ask(q); }}>
        <input ref={box} aria-label="Ask Pipsphere" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ask about today…"
          className="min-w-0 flex-1 bg-transparent py-2 text-sm text-ink outline-none placeholder:text-muted" />
        <button type="submit" aria-label="Ask" disabled={busy || q.trim().length < 3}
          className="grid h-9 w-9 shrink-0 cursor-pointer place-items-center rounded-control bg-accent text-on-accent disabled:opacity-45">
          <ArrowUp size={20} aria-hidden /></button>
      </form>
      <div className="mt-2 flex items-center gap-2 text-sm text-muted">
        <span>Answered by</span>
        <div role="group" aria-label="Who answers" className="flex rounded-control bg-paper-2 p-0.5">
          {([["local", `this ${PC}`], ["kimi", "Kimi"]] as const).map(([k, label]) => (
            <button key={k} type="button" aria-pressed={engine === k} onClick={() => setEngine(k)}
              className={engine === k ? "rounded-row bg-surface px-2.5 py-0.5 text-sm font-semibold text-ink"
                : "cursor-pointer rounded-row px-2.5 py-0.5 text-sm font-semibold text-muted hover:text-ink"}>{label}</button>))}
        </div>
      </div>
    </div>
  );
}

function cn2(...a: string[]) { return a.join(" "); }
