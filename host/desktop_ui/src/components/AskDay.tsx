import { ArrowUp, Loader2, Mic, Square } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { DayAnswer } from "../api/client";
import { useLive, usePip } from "../api/live";
import type { ChatLine, DayQuestion, DaySummaryInfo } from "../api/types";
import { openChat, useChats } from "../lib/chats";
import { todayIso } from "../lib/utils";
import { VoiceOffer } from "./VoiceOffer";
import { useVoicePack } from "../lib/voicePack";
import { PipMark } from "./PipMark";
import { Button } from "./ui/button";
import { Input } from "./ui/primitives";
import { DateInput, TimeInput } from "./ui/controls";
import { PC } from "../lib/platform";

/* Ask and the spoken day summary share one panel: PIP in the middle, a few prompts, and the question
   field along the bottom. Asking does not plan a task. "Read your day" is the spoken summary. */

const ACTIVE = ["speaking", "listening", "stopping"];
const PROMPTS = [
  "What's on my plate today?",
  "What's coming up?",
  "What should I focus on?",
];

function plural(n: number, w: string) { return `${n} ${w}${n === 1 ? "" : "s"}`; }

function Question({ q, n, total, mic }: { q: DayQuestion; n: number; total: number; mic?: string | null }) {
  const { run } = useLive();
  const [day, setDay] = useState(q.due_date ?? todayIso(1));
  const [time, setTime] = useState(q.due_time ?? "09:00");
  const [text, setText] = useState("");
  const send = (a: DayAnswer) => void run(() => api.answerDaySummary(a));
  return (
    <div className="rounded-xl bg-tint-reminder px-4 py-3 text-left" aria-label="Question">
      <p className="text-base text-ink-2">{total > 1 ? `${n} of ${total} · ` : ""}from {q.meeting}{q.owner && !q.mine ? ` · ${q.owner}'s` : ""}</p>
      <p className="mt-1 text-lg font-semibold text-ink">{q.task}</p>
      <p className="mt-1 flex items-center gap-1.5 text-base text-muted"><Mic size={18} aria-hidden />
        {mic === "pc" ? `Listening on this ${PC}'s microphone. Say a day, task, not mine, or skip.`
          : mic === "pip" ? "PIP is listening. Say a day, task, not mine, or skip."
          : "Say the wake word and a day, or hold KEY, or answer here."}</p>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <DateInput aria-label="Reminder day" className="h-8 w-40" value={day} onChange={(e) => setDay(e.target.value)} />
        <TimeInput aria-label="Reminder time" className="h-8 w-28" value={time} onChange={(e) => setTime(e.target.value)} />
        <Button size="sm" variant="secondary" onClick={() => send({ action: "reminder", date: day, time })}>Remind me</Button>
        <Button size="sm" onClick={() => send({ action: "task", date: day, time })}>Make it a task</Button>
        <Button size="sm" variant="ghost" onClick={() => send({ action: "park" })}>Park</Button>
        <Button size="sm" variant="ghost" onClick={() => send({ action: "dismiss" })}>Not mine</Button>
        <Button size="sm" variant="ghost" onClick={() => send({ action: "skip" })}>Skip</Button>
      </div>
      <form className="mt-2 flex gap-2" onSubmit={(e) => { e.preventDefault(); if (text.trim()) { send({ text }); setText(""); } }}>
        <Input aria-label="Type an answer" className="h-8" placeholder="Or type it: Friday at 10" value={text}
          onChange={(e) => setText(e.target.value)} />
      </form>
    </div>
  );
}

export function AskDay() {
  const { run, daySession } = useLive();
  const pip = usePip();
  const { openId, threads } = useChats();
  const [q, setQ] = useState("");
  const [engine, setEngine] = useState<"local" | "kimi">("local");
  const [answeredBy, setAnsweredBy] = useState<"local" | "kimi">("local");
  // the conversation on screen: a chat from the host's list (Recent), continued by each question
  const [chat, setChat] = useState<{ id: string; kind: "ask" | "day"; title: string } | null>(null);
  const [talk, setTalk] = useState<ChatLine[]>([]);
  const [pending, setPending] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const voice = useVoicePack().v;
  const [needVoice, setNeedVoice] = useState(false);
  const [hiddenLive, setHiddenLive] = useState<string | null>(null);
  const [info, setInfo] = useState<DaySummaryInfo | null>(null);
  const load = useCallback(() => void api.daySummary(true).then(setInfo).catch(() => undefined), []);
  useEffect(load, [load]);
  const session = daySession ?? info?.session;
  const running = !!session && ACTIVE.includes(session.status);
  const wasRunning = useRef(false);
  useEffect(() => {
    if (wasRunning.current && !running) load();
    wasRunning.current = running;
  }, [running, load]);
  const log = useRef<HTMLOListElement>(null);
  const lines = session?.lines ?? [];
  const liveId = session && session.status !== "idle" ? `day:${session.started_at || "current"}` : null;
  const talkEnd = useRef<HTMLDivElement>(null);
  // the chat on screen was removed under Recent (or another one is opening): show nothing of it
  const gone = !!chat && openId !== chat.id;
  const current = gone ? null : chat;
  const shown = gone ? [] : talk;
  useEffect(() => { log.current?.scrollTo({ top: log.current.scrollHeight }); }, [lines.length]);
  useEffect(() => { talkEnd.current?.scrollIntoView({ block: "nearest" }); }, [talk.length, pending, busy]);
  // a chat picked under Recent opens here (a finished readout is kept by the host, chats.py)
  useEffect(() => {
    if (!openId || openId === chat?.id) return;
    let alive = true;
    api.chat(openId).then((t) => {
      if (!alive || t.kind === "meeting") return;  // questions about meetings open on their own page
      setChat({ id: t.id, kind: t.kind, title: t.title });
      setTalk(t.lines);
      setPending("");
      setErr("");
    }).catch(() => { if (alive) openChat(null); });
    return () => { alive = false; };
  }, [openId, chat?.id]);

  const ask = async (text: string, engine: "local" | "kimi") => {
    const message = text.trim();
    if (message.length < 3 || busy) return;
    // a question continues the Ask PIP chat on screen; on a day readout (or nothing) it starts a new chat
    const goOn = current?.kind === "ask" ? current.id : null;
    if (!goOn) { setTalk([]); setChat(null); }
    setPending(message);
    setQ("");
    setAnsweredBy(engine);
    setBusy(true);
    setErr("");
    try {
      const r = await api.askDay(message, engine, goOn);
      setTalk((t) => [...(goOn ? t : []), { who: "you", text: message }, { who: "pip", text: r.answer, engine: r.engine }]);
      setPending("");
      if (r.chat_id) {
        setChat({ id: r.chat_id, kind: "ask", title: goOn ? (current?.title ?? message) : message });
        openChat(r.chat_id);
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Couldn't answer that.");
    } finally {
      setBusy(false);
    }
  };
  const start = (output: "pip" | "pc") => {
    if (voice && !voice.ready && voice.supported) { setNeedVoice(true); return; }  // offer the voice instead of an error
    setHiddenLive(null);
    setChat(null);
    setTalk([]);
    openChat(null);
    void run(() => api.startDaySummary(output));
  };
  const fresh = () => {
    if (running) void run(() => api.stopDaySummary());
    if (liveId) setHiddenLive(liveId);
    setQ("");
    setChat(null);
    setTalk([]);
    setPending("");
    setErr("");
    openChat(null);
  };

  const f = info?.preview?.facts;
  const spoken = session?.waiting && session.questions && session.question != null ? session.questions[session.question] : null;
  const liveOpen = !!session && session.status !== "idle" && hiddenLive !== liveId;
  const showLog = liveOpen && lines.length > 0;
  const title = current?.title ?? threads.find((t) => t.id === openId && t.kind !== "meeting")?.title;
  const chatting = shown.length > 0 || !!pending || busy || !!err || showLog || (liveOpen && (!!spoken || running));
  const facts = f && (f.today.done.length + f.today.open.length > 0
    ? `${f.today.done.length} of ${f.today.done.length + f.today.open.length} tasks done`
    : "Nothing planned today")
    + (f && f.meetings.length > 0 ? ` · ${plural(f.meetings.length, "meeting")}` : "")
    + (f && f.questions.length > 0 ? ` · ${plural(f.questions.length, "action item")} to decide` : "")
    + (f ? ` · tomorrow: ${f.tomorrow.items.length ? plural(f.tomorrow.items.length, "item") : "clear"}` : "");

  return (
    <section aria-label="Ask about your day" className="flex min-h-[32rem] flex-1 flex-col">
      <div className="relative z-20 mb-4 flex shrink-0 items-center justify-between gap-3">
        <h2 className="min-w-0 truncate text-lg font-bold text-ink" title={title}>{title ?? "Ask Pipsphere"}</h2>
        <button type="button" onClick={fresh}
          className="rounded-full border border-line bg-surface px-3 py-1.5 text-sm font-semibold text-ink-2 hover:bg-paper-2">
          New chat</button>
      </div>

      {chatting ? (
        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto pr-1">
          {shown.length > 0 && (
            <ol className="space-y-4" aria-label={title ?? "Chat"}>
              {shown.map((l, i) => l.who === "you" ? (
                <li key={i} className="ml-8 text-right text-lg font-semibold text-ink">{l.text}</li>
              ) : (
                <li key={i}>
                  <p className="whitespace-pre-line text-lg leading-relaxed text-ink">{l.text}</p>
                  {l.engine && <p className="mt-1 text-sm text-muted">{l.engine === "kimi" ? "Answered by Kimi" : `Answered on this ${PC}`}</p>}
                </li>))}
            </ol>
          )}
          {pending && <p className="ml-8 text-right text-lg font-semibold text-ink">{pending}</p>}
          {busy && <p className="flex items-center gap-2 text-base text-muted"><Loader2 size={18} className="animate-spin" aria-hidden />
            {answeredBy === "kimi" ? "Kimi is answering…" : `Answering on this ${PC}…`}</p>}
          {err && <p role="alert" className="text-base text-danger">{err}</p>}
          <div ref={talkEnd} />
          {!current && (showLog || (liveOpen && (running || spoken))) && (
            <div aria-label="Your day">
              <div className="mb-2 flex items-center justify-between gap-2">
                <p className="text-base font-semibold text-ink">
                  {running ? (session?.status === "listening" ? "Listening" : "Reading your day") : "Your day"}
                </p>
                {running && <Button size="sm" variant="danger" onClick={() => void run(() => api.stopDaySummary())}>
                  <Square size={16} aria-hidden /> Stop</Button>}
              </div>
              {showLog && (
                <ol ref={log} className="max-h-64 space-y-2 overflow-y-auto text-base" aria-label="What was said">
                  {lines.map((l, i) => (
                    <li key={i} className={l.who === "you" ? "text-right text-accent-ink" : "text-ink-2"}>{l.text}</li>))}
                </ol>
              )}
              {spoken && session?.questions && <div className="mt-3"><Question key={`${spoken.meeting_id}:${spoken.index}`} q={spoken}
                n={(session.question ?? 0) + 1} total={session.questions.length} mic={session.mic} /></div>}
              {session?.status === "error" && <p role="alert" className="mt-2 text-base text-danger">{session.error}</p>}
            </div>
          )}
        </div>
      ) : (
        <div className="flex flex-1 flex-col items-center justify-center px-2 py-6 text-center">
          <span className="mb-4 grid h-24 w-24 place-items-center rounded-full bg-paper-2">
            <PipMark size={68} /></span>
          <p className="text-lg font-bold text-ink">Ask Pipsphere</p>
          {facts && <p className="mt-2 max-w-sm text-base leading-relaxed text-muted">{facts}</p>}
          <div className="mt-5 flex w-full max-w-sm flex-col gap-2">
            {PROMPTS.map((prompt) => (
              <button key={prompt} type="button" onClick={() => void ask(prompt, engine)}
                className="rounded-control bg-paper-2 px-4 py-2.5 text-left text-base text-ink hover:bg-line">
                {prompt}</button>
            ))}
            <button type="button" onClick={() => start("pc")}
              className="rounded-control bg-paper-2 px-4 py-2.5 text-left text-base text-ink hover:bg-line">
              Read your day</button>
            {pip.known && <button type="button" disabled={!pip.linked} onClick={() => start("pip")}
              className="rounded-control bg-paper-2 px-4 py-2.5 text-left text-base text-ink hover:bg-line disabled:opacity-45">
              Read it on PIP</button>}
            {needVoice && <VoiceOffer why="Pipsphere needs a voice to read your day aloud." />}
          </div>
        </div>
      )}

      <form className="mt-4 flex items-center gap-2 rounded-row bg-paper-2 py-1.5 pl-4 pr-1.5"
        onSubmit={(e) => { e.preventDefault(); void ask(q, engine); }}>
        <input id="ask-day-input" aria-label="Ask about today or upcoming" value={q} onChange={(e) => setQ(e.target.value)}
          placeholder="Ask about today…"
          className="min-w-0 flex-1 bg-transparent py-2 text-base text-ink outline-none placeholder:text-muted" />
        <button type="submit" aria-label="Ask" disabled={busy || q.trim().length < 3}
          className="grid h-9 w-9 shrink-0 place-items-center rounded-control bg-ink text-paper disabled:opacity-45">
          <ArrowUp size={20} aria-hidden /></button>
      </form>
      {/* who answers sits under the field, so the field keeps its width in a narrow panel */}
      <div className="mt-2 flex items-center gap-2 text-sm text-muted">
        <span>Answered by</span>
        <div role="group" aria-label="Who answers" className="flex rounded-control bg-paper-2 p-0.5">
          {([["local", `this ${PC}`], ["kimi", "Kimi"]] as const).map(([id, label]) => (
            <button key={id} type="button" aria-pressed={engine === id} onClick={() => setEngine(id)}
              className={engine === id
                ? "rounded-row bg-surface px-2.5 py-0.5 text-sm font-semibold text-ink"
                : "rounded-row px-2.5 py-0.5 text-sm font-semibold text-muted hover:text-ink"}>
              {label}</button>
          ))}
        </div>
      </div>
    </section>
  );
}
