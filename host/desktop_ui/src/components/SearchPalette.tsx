import * as D from "@radix-ui/react-dialog";
import { Search } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api/client";
import { useLive } from "../api/live";
import type { MeetingListItem, NoteBrief, Reminder, Task } from "../api/types";
import { hrefOf, type HomeKind } from "../lib/links";
import { shortDay } from "../lib/taskView";
import { cn } from "../lib/utils";
import { Pill, type PillKind } from "./ui/pill";

/* Search everything (Ctrl+K, or the magnifier in the sidebar): tasks, reminders, alarms, notes and meetings by
   name (and a task's or reminder's note), each opening in its home tab, deep-linked to the item (lib/links.ts).
   Read on open from the host; nothing is sent anywhere else. */

type Hit = { kind: HomeKind; id: string; title: string; sub: string; done: boolean; meeting_id?: string; text: string };
const PILL: Record<HomeKind, PillKind> = {
  task: "task", reminder: "reminder", alarm: "alarm", meeting: "meeting", event: "event", note: "neutral",
};
const LABEL: Record<HomeKind, string> = {
  task: "Task", reminder: "Reminder", alarm: "Alarm", meeting: "Meeting", event: "Event", note: "Note",
};

function localDay(utc: string): string {
  const d = new Date(utc);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** Ctrl+K anywhere (also while typing) opens the search. */
export function useSearchHotkey(open: () => void) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && !e.altKey && (e.key === "k" || e.key === "K")) { e.preventDefault(); open(); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);
}

export function SearchPalette({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  // Radix mounts the content only while open, so the body starts fresh (empty query) every time
  return (
    <D.Root open={open} onOpenChange={onOpenChange}>
      <D.Portal>
        <D.Overlay className="fixed inset-0 z-40 bg-ink/25" />
        <D.Content aria-label="Search" className="fixed left-1/2 top-[12vh] z-50 w-[min(92vw,600px)] -translate-x-1/2 overflow-hidden
          rounded-[var(--radius-card)] bg-surface shadow-raised focus:outline-none">
          <D.Title className="sr-only">Search</D.Title>
          <D.Description className="sr-only">Find a task, reminder, alarm, note or meeting and open it.</D.Description>
          <Body close={() => onOpenChange(false)} />
        </D.Content>
      </D.Portal>
    </D.Root>
  );
}

function Body({ close }: { close: () => void }) {
  const { state } = useLive();
  const nav = useNavigate();
  const [q, setQ] = useState("");
  const [sel, setSel] = useState(0);
  const [data, setData] = useState<{ tasks: Task[]; reminders: Reminder[]; notes: NoteBrief[]; meetings: MeetingListItem[] }>(
    { tasks: [], reminders: [], notes: [], meetings: [] });
  const list = useRef<HTMLUListElement>(null);
  useEffect(() => {
    void Promise.allSettled([api.tasks(), api.reminders(), api.notes(), api.meetings()]).then(([t, r, n, m]) => setData({
      tasks: t.status === "fulfilled" ? t.value : [], reminders: r.status === "fulfilled" ? r.value : [],
      notes: n.status === "fulfilled" ? n.value.notes : [], meetings: m.status === "fulfilled" ? m.value.meetings : [],
    }));
  }, []);

  const hits = useMemo((): Hit[] => {
    const all = [
      ...data.tasks.map((t) => ({ kind: "task" as const, id: t.id, title: t.title, done: t.status === "COMPLETED",
        sub: `${shortDay(t.target_date)}${t.start_hhmm ? ` · ${t.start_hhmm}` : ""}`, text: t.note ?? "" })),
      ...data.reminders.map((r) => ({ kind: "reminder" as const, id: r.id, title: r.title, done: !!r.done,
        sub: `${shortDay(localDay(r.due_utc))} · ${new Date(r.due_utc).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`,
        text: r.note ?? "" })),
      ...(state?.alarms ?? []).map((a) => ({ kind: "alarm" as const, id: a.id, title: a.title, done: !a.enabled,
        sub: `${a.local_hhmm}${a.schedule_kind === "RECURRING" ? ` · ${(a.rrule_days ?? "").replaceAll(",", " ")}` : ""}`, text: "" })),
      ...data.notes.map((n) => ({ kind: "note" as const, id: n.id, title: n.title || "Untitled", done: false,
        sub: n.folder ? `${n.folder} · ${shortDay(n.updated_at.slice(0, 10))}` : shortDay(n.updated_at.slice(0, 10)), text: "" })),
      ...data.meetings.map((m) => ({ kind: "meeting" as const, id: m.id, meeting_id: m.id, title: m.title, done: false,
        sub: shortDay(localDay(m.started_at)), text: m.speaker_names.join(" ") })),
    ];
    const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
    if (!words.length) return [];
    const score = (h: Hit) => {
      const t = h.title.toLowerCase();
      if (!words.every((w) => t.includes(w) || h.text.toLowerCase().includes(w))) return -1;
      return (t.startsWith(words[0]) ? 4 : 0) + (words.every((w) => t.includes(w)) ? 2 : 0) + (h.done ? 0 : 1);
    };
    return (all as Hit[]).map((h) => ({ h, s: score(h) })).filter((x) => x.s >= 0).sort((a, b) => b.s - a.s).slice(0, 30).map((x) => x.h);
  }, [q, data, state?.alarms]);

  const go = (h: Hit | undefined) => {
    if (!h) return;
    close();
    nav(hrefOf({ kind: h.kind, id: h.id, meeting_id: h.meeting_id }));
  };
  useEffect(() => { list.current?.querySelector(`[data-i="${sel}"]`)?.scrollIntoView({ block: "nearest" }); }, [sel]);

  return (
    <>
          <div className="flex items-center gap-3 px-5 py-4">
            <Search size={18} aria-hidden className="shrink-0 text-muted" />
            <input autoFocus value={q} placeholder="Search tasks, reminders, alarms, notes, meetings" aria-label="Search everything"
              onChange={(e) => { setQ(e.target.value); setSel(0); }}
              onKeyDown={(e) => {
                if (e.key === "ArrowDown") { e.preventDefault(); setSel((i) => Math.min(hits.length - 1, i + 1)); }
                if (e.key === "ArrowUp") { e.preventDefault(); setSel((i) => Math.max(0, i - 1)); }
                if (e.key === "Enter") { e.preventDefault(); go(hits[sel]); }
              }}
              className="min-w-0 flex-1 bg-transparent text-[17px] text-ink placeholder:text-muted focus:outline-none" />
            <kbd className="rounded-[var(--radius-tag)] bg-paper-2 px-1.5 py-0.5 text-[11px] font-semibold text-muted">Esc</kbd>
          </div>
          {q.trim() && (
            <ul ref={list} role="listbox" aria-label="Results" className="max-h-[55vh] overflow-y-auto px-3 pb-3">
              {hits.length === 0 && <li className="rounded-[10px] bg-paper-2 px-4 py-6 text-center text-sm text-muted">Nothing found for “{q.trim()}”.</li>}
              {hits.map((h, i) => (
                <li key={`${h.kind}:${h.id}`} data-i={i} role="option" aria-selected={i === sel}>
                  <button type="button" onClick={() => go(h)} onMouseMove={() => setSel(i)} data-testid="search-hit"
                    className={cn("flex w-full items-center gap-3 rounded-[10px] px-3 py-2 text-left", i === sel && "bg-paper-2")}>
                    <span className="min-w-0 flex-1">
                      <span className={cn("block truncate text-[15px] font-medium text-ink", h.done && "text-done line-through")}>{h.title}</span>
                      <span className="tabular block truncate text-[13px] text-muted">{h.sub}</span>
                    </span>
                    <Pill kind={PILL[h.kind]} className="shrink-0">{LABEL[h.kind]}</Pill>
                  </button>
                </li>))}
            </ul>)}
    </>
  );
}
