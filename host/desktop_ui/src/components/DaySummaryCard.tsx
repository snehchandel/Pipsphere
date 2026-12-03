import { Loader2, Mic, MonitorSpeaker, Square, Volume2 } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { DayAnswer } from "../api/client";
import { useLive, usePip } from "../api/live";
import type { DayQuestion, DaySummaryInfo } from "../api/types";
import { todayIso } from "../lib/utils";
import { Button } from "./ui/button";
import { Badge, Card, CardTitle, Input } from "./ui/primitives";

/* "Your day": PIP reads a short summary of today and tomorrow out loud (on PIP or this PC, with a local voice), then
   asks about each action item today's meetings left: answer by voice, or with these buttons. */

const ACTIVE = ["speaking", "listening", "stopping"];

function plural(n: number, w: string) { return `${n} ${w}${n === 1 ? "" : "s"}`; }

function Question({ q, n, total, mic }: { q: DayQuestion; n: number; total: number; mic?: string | null }) {
  const { run } = useLive();
  const [day, setDay] = useState(q.due_date ?? todayIso(1));
  const [time, setTime] = useState(q.due_time ?? "09:00");
  const [text, setText] = useState("");
  const send = (a: DayAnswer) => void run(() => api.answerDaySummary(a));
  return (
    <div className="rounded-xl bg-tint-reminder px-4 py-3" aria-label="Question">
      <p className="meta">{total > 1 ? `${n} of ${total} · ` : ""}from {q.meeting}{q.owner && !q.mine ? ` · ${q.owner}'s` : ""}</p>
      <p className="mt-0.5 font-semibold text-ink">{q.task}</p>
      <p className="mt-1 flex items-center gap-1.5 text-xs text-muted"><Mic size={12} aria-hidden />
        {mic === "pc" ? "Listening on this PC's microphone - say a day, 'task', 'not mine' or 'skip'."
          : mic === "pip" ? "PIP is listening - say a day, 'task', 'not mine' or 'skip'."
          : "Say “Hi ESP” and a day, or hold KEY - or answer here."}</p>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Input type="date" aria-label="Reminder day" className="h-8 w-40" value={day} onChange={(e) => setDay(e.target.value)} />
        <Input type="time" aria-label="Reminder time" className="h-8 w-28" value={time} onChange={(e) => setTime(e.target.value)} />
        <Button size="sm" variant="primary" onClick={() => send({ action: "reminder", date: day, time })}>Remind me</Button>
        <Button size="sm" onClick={() => send({ action: "task", date: day, time })}>Make it a task</Button>
        <Button size="sm" variant="ghost" onClick={() => send({ action: "park" })}>Park</Button>
        <Button size="sm" variant="ghost" onClick={() => send({ action: "dismiss" })}>Not mine</Button>
        <Button size="sm" variant="ghost" onClick={() => send({ action: "skip" })}>Skip</Button>
      </div>
      <form className="mt-2 flex gap-2" onSubmit={(e) => { e.preventDefault(); if (text.trim()) { send({ text }); setText(""); } }}>
        <Input aria-label="Type an answer" className="h-8" placeholder="Or type it: “Friday at 10”" value={text}
          onChange={(e) => setText(e.target.value)} />
      </form>
    </div>
  );
}

export function DaySummaryCard() {
  const { run, daySession } = useLive();
  const pip = usePip();
  const [info, setInfo] = useState<DaySummaryInfo | null>(null);
  const load = useCallback(() => void api.daySummary(true).then(setInfo).catch(() => undefined), []);
  useEffect(load, [load]);
  const session = daySession ?? info?.session;
  const running = !!session && ACTIVE.includes(session.status);
  const wasRunning = useRef(false);
  useEffect(() => {  // a summary just ended: refresh what's left
    if (wasRunning.current && !running) load();
    wasRunning.current = running;
  }, [running, load]);
  const log = useRef<HTMLOListElement>(null);
  useEffect(() => { log.current?.scrollTo({ top: log.current.scrollHeight }); }, [session?.lines?.length]);
  if (!info) return null;
  const f = info.preview?.facts;
  const q = session?.waiting && session.questions && session.question != null ? session.questions[session.question] : null;
  const start = (output: "pip" | "pc") => void run(() => api.startDaySummary(output));
  const lines = session?.lines ?? [];
  const showLog = lines.length > 0 && (running || session?.status === "done");
  return (
    <Card aria-label="Your day">
      <CardTitle aside={running
        ? <Button size="sm" variant="danger" onClick={() => void run(() => api.stopDaySummary())}><Square size={13} aria-hidden /> Stop</Button>
        : <div className="flex gap-2">
            {pip.known && <Button size="sm" variant="primary" disabled={!pip.linked} onClick={() => start("pip")}>
              <Volume2 size={14} aria-hidden /> Read on PIP</Button>}
            <Button size="sm" variant={pip.known ? "outline" : "primary"} onClick={() => start("pc")}>
              <MonitorSpeaker size={14} aria-hidden /> Read on this PC</Button>
          </div>}>
        <span className="inline-flex items-center gap-2">Your day
          {running && <Badge tone="accent"><Loader2 size={11} className="animate-spin" aria-hidden />
            {session?.status === "listening" ? "Listening" : "Reading"}</Badge>}</span>
      </CardTitle>
      {f && !running && (
        <p className="text-sm text-ink-2">
          {f.today.done.length + f.today.open.length > 0
            ? `${f.today.done.length} of ${f.today.done.length + f.today.open.length} tasks done`
            : "Nothing planned today"}
          {f.meetings.length > 0 && ` · ${plural(f.meetings.length, "meeting")}`}
          {f.questions.length > 0 && <> · <strong>{plural(f.questions.length, "action item")}</strong> to decide</>}
          {` · tomorrow: ${f.tomorrow.items.length ? plural(f.tomorrow.items.length, "item") : "clear"}`}
        </p>
      )}
      {!running && !showLog && <p className="mt-1 text-xs text-muted">PIP reads it out with a voice that runs on this PC,
        then asks what to do with each action item.{info.settings.time && ` Every day at ${info.settings.time}.`}</p>}
      {showLog && (
        <ol ref={log} className="mt-3 max-h-52 space-y-1.5 overflow-y-auto pr-1 text-sm" aria-label="What was said">
          {lines.map((l, i) => (
            <li key={i} className={l.who === "you" ? "text-right text-accent-ink" : "text-ink-2"}>{l.text}</li>))}
        </ol>
      )}
      {q && session?.questions && <div className="mt-3"><Question key={`${q.meeting_id}:${q.index}`} q={q}
        n={(session.question ?? 0) + 1} total={session.questions.length} mic={session.mic} /></div>}
      {session?.status === "error" && <p role="alert" className="mt-2 text-sm text-danger">{session.error}</p>}
    </Card>
  );
}
