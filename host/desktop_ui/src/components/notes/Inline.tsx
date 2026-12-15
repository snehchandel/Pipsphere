import { Bell, FileText, SquareCheck } from "lucide-react";
import type { MouseEvent, ReactNode } from "react";

/* A block's text as it reads when it isn't being edited (ADR-054): **bold**, _italic_, `code`, [links](https://...),
   [[links between pages]] and [@mentions](pip:task/<id>) of tasks and reminders. The text itself stays Markdown. */

type Handlers = { onPage: (title: string) => void; onMention: (kind: string, id: string) => void };

const RULES: { rx: RegExp; render: (m: RegExpExecArray, key: string, h: Handlers) => ReactNode }[] = [
  { rx: /\[@([^\]\n]+)\]\(pip:(task|reminder)\/([\w-]+)\)/, render: (m, key, h) => {
    const Icon = m[2] === "task" ? SquareCheck : Bell;
    return (
      <button key={key} type="button" data-mention={m[2]} title={`Open this ${m[2]}`}
        className={`mx-px inline-flex items-center gap-1 rounded-full px-1.5 align-baseline text-[0.92em] font-semibold ${
          m[2] === "task" ? "bg-tint-task text-tint-task-ink" : "bg-tint-reminder text-tint-reminder-ink"} hover:underline`}
        onMouseDown={stop} onClick={(e) => { stop(e); h.onMention(m[2], m[3]); }}>
        <Icon size={12} aria-hidden />{m[1]}</button>);
  } },
  { rx: /\[\[([^[\]|#\n]+)(?:#[^[\]|\n]*)?(?:\|([^[\]\n]+))?\]\]/, render: (m, key, h) => (
    <button key={key} type="button" data-page-link={m[1].trim()} title={`Open ${m[1].trim()}`}
      className="mx-px inline-flex items-center gap-1 rounded-control px-1 align-baseline font-semibold text-ink underline decoration-line-strong underline-offset-2 hover:bg-paper-2"
      onMouseDown={stop} onClick={(e) => { stop(e); h.onPage(m[1].trim()); }}>
      <FileText size={13} aria-hidden className="text-muted" />{m[2] ?? m[1]}</button>) },
  { rx: /\[([^\]\n]+)\]\(((?:https?:|mailto:)[^)\s]+)\)/, render: (m, key) => (
    <a key={key} href={m[2]} target="_blank" rel="noreferrer" onMouseDown={stop} onClick={stop}
      className="text-event underline underline-offset-2">{m[1]}</a>) },
  { rx: /`([^`\n]+)`/, render: (m, key) => (
    <code key={key} className="rounded-inner bg-paper-2 px-1 font-mono text-[0.9em] text-ink">{m[1]}</code>) },
  { rx: /\*\*([^*\n]+)\*\*/, render: (m, key, h) => <strong key={key} className="font-bold">{inline(m[1], h, key)}</strong> },
  { rx: /(?<![\w*])[*_]([^*_\n]+)[*_](?![\w*])/, render: (m, key, h) => <em key={key}>{inline(m[1], h, key)}</em> },
];

function stop(e: MouseEvent) { e.stopPropagation(); }

export function inline(text: string, h: Handlers, prefix = "i"): ReactNode[] {
  const out: ReactNode[] = [];
  let rest = text;
  let n = 0;
  while (rest) {
    let best: { m: RegExpExecArray; r: (typeof RULES)[number] } | null = null;
    for (const r of RULES) {
      const m = r.rx.exec(rest);
      if (m && (!best || m.index < best.m.index)) best = { m, r };
    }
    if (!best) { out.push(rest); break; }
    if (best.m.index) out.push(rest.slice(0, best.m.index));
    out.push(best.r.render(best.m, `${prefix}-${n++}`, h));
    rest = rest.slice(best.m.index + best.m[0].length);
  }
  return out;
}

export function Inline({ text, onPage, onMention }: { text: string } & Handlers) {
  return <>{inline(text, { onPage, onMention })}</>;
}
