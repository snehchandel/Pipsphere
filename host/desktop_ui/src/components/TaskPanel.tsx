import { Bell, CalendarClock, FileText, Link2, NotebookPen, Play, Plus, SquareCheck, Sparkles, Trash2, Users, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api/client";
import { useLive } from "../api/live";
import type { Folder, NoteBrief, Tag, Task, TaskRelated } from "../api/types";
import { PRIORITIES, STAGES, sourceLabel, stageOf, type Stage } from "../lib/taskView";
import { cn, todayIso } from "../lib/utils";
import { breakDown, focusItem } from "./SidePanels";
import { StepList } from "./StepList";
import { Button } from "./ui/button";
import { EditableText } from "./ui/editable";
import { Pill } from "./ui/pill";
import { Input, Label, Select, Textarea } from "./ui/primitives";

/* The Tasks page's right panel: always there. With a task picked it edits it (every field saves as you leave it);
   otherwise it is the new-task form. Fields: name, status, date + time, importance, repeats, folder, tags,
   description, steps, and what the task is connected to (its meeting or note, linked notes, notes and tasks that
   share a tag). */

const DAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"];

/** Where a task came from, as a pill; a meeting or a note opens it. */
export function SourcePill({ task, meetingTitle }: { task: Pick<Task, "source" | "source_ref">; meetingTitle?: string }) {
  const src = task.source ?? "";
  if (!src) return null;
  const icon = { meeting: Users, note: NotebookPen, reminder: Bell, brain_dump: Sparkles, manual: SquareCheck }[src] ?? FileText;
  const Icon = icon;
  const body = <><Icon size={12} aria-hidden className="shrink-0" />
    <span className="truncate">{src === "meeting" && meetingTitle ? meetingTitle : sourceLabel(src)}</span></>;
  const cls = "inline-flex min-w-0 max-w-[16rem] items-center gap-1 rounded-full bg-paper-2 px-2 py-px text-[12px] font-semibold leading-5 text-ink-2";
  const to = src === "meeting" && task.source_ref ? `/meetings?id=${task.source_ref}`
    : src === "note" && task.source_ref ? `/notes/${task.source_ref}` : null;
  return to ? (
    <Link to={to} className={cn(cls, "hover:bg-accent-soft hover:underline")} onClick={(e) => e.stopPropagation()}
      title={src === "meeting" ? "Open the meeting's recording and summary" : "Open the note"}>{body}</Link>
  ) : <span className={cls} title={`Came from: ${sourceLabel(src)}`}>{body}</span>;
}

/** Tags: existing ones are offered as you type; a new name makes a new tag. */
/** typedOnly: offer existing tags only once the user types part of one (the calendar's quick add). */
export function TagEditor({ value, onChange, all, id, typedOnly = false }: { value: string[]; onChange: (v: string[]) => void; all: Tag[]; id: string; typedOnly?: boolean }) {
  const [text, setText] = useState("");
  const add = (raw: string) => {
    const name = raw.trim().replace(/^#/, "").slice(0, 32);
    if (!name || value.some((v) => v.toLowerCase() === name.toLowerCase())) { setText(""); return; }
    const known = all.find((t) => t.name.toLowerCase() === name.toLowerCase());
    onChange([...value, known?.name ?? name]);
    setText("");
  };
  const offer = typedOnly && !text.trim() ? [] : all.filter((t) => !value.some((v) => v.toLowerCase() === t.name.toLowerCase())
    && (!text || t.name.toLowerCase().includes(text.toLowerCase()))).slice(0, 6);
  return (
    <div>
      <div className="flex flex-wrap items-center gap-1 rounded-lg border border-line bg-surface px-2 py-1.5 focus-within:border-accent">
        {value.map((v) => (
          <span key={v} className="inline-flex items-center gap-0.5 rounded-[var(--radius-tag)] bg-paper-2 py-0.5 pl-2 pr-0.5 text-xs font-semibold text-ink-2">
            {v}<button type="button" aria-label={`Remove tag ${v}`} onClick={() => onChange(value.filter((x) => x !== v))}
              className="grid h-4 w-4 place-items-center rounded-full hover:bg-line"><X size={11} aria-hidden /></button></span>))}
        <input id={id} value={text} onChange={(e) => setText(e.target.value)} placeholder={value.length ? "" : "Add a tag"}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === ",") { e.preventDefault(); add(text); }
            if (e.key === "Backspace" && !text && value.length) onChange(value.slice(0, -1));
          }}
          onBlur={() => text && add(text)}
          className="min-w-20 flex-1 bg-transparent py-0.5 text-sm text-ink placeholder:text-muted focus:outline-none" />
      </div>
      {offer.length > 0 && (
        <div className="mt-1 flex flex-wrap gap-1" aria-label="Existing tags">
          {offer.map((t) => (
            <button key={t.id} type="button" onMouseDown={(e) => e.preventDefault()} onClick={() => add(t.name)}
              className="rounded-[var(--radius-tag)] border border-dashed border-line-strong px-1.5 py-0.5 text-xs text-muted hover:bg-paper-2 hover:text-ink">
              + {t.name}</button>))}
        </div>)}
    </div>
  );
}

export function FolderSelect({ value, folders, onChange, id }: { value: string; folders: Folder[]; onChange: (v: string) => void; id: string }) {
  return (
    <Select id={id} value={value} onChange={async (e) => {
      if (e.target.value !== "__new") { onChange(e.target.value); return; }
      const name = window.prompt("Name of the new folder")?.trim();
      if (!name) return;
      const f = await api.newFolder(name);
      onChange(f.id);
    }}>
      <option value="">No folder</option>
      {folders.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
      <option value="__new">New folder…</option>
    </Select>
  );
}

function StageSwitch({ value, onChange }: { value: Stage; onChange: (s: Stage) => void }) {
  return (
    <div role="radiogroup" aria-label="Status" className="grid grid-cols-3 gap-1 rounded-[10px] bg-paper-2 p-1">
      {STAGES.map((s) => (
        <button key={s.key} type="button" role="radio" aria-checked={value === s.key} onClick={() => onChange(s.key)}
          className={cn("rounded-[8px] px-2 py-1 text-xs font-semibold",
            value === s.key ? "bg-surface text-ink shadow-card" : "text-muted hover:text-ink")}>{s.label}</button>))}
    </div>
  );
}

/** Move a task to a board column / status (the board's drag and the panel's switch use this). */
export function setStage(t: Task, s: Stage) {
  if (s === "done") return api.patchTask(t.id, { status: "COMPLETED", board: "" });
  return api.patchTask(t.id, { board: s, ...(t.status === "COMPLETED" ? { status: "SCHEDULED" } : {}) });
}

export function NewTaskForm({ folders, allTags, defaults, onMade, onCancel }: {
  folders: Folder[]; allTags: Tag[]; defaults?: { folder_id?: string; date?: string }; onMade: (id: string) => void; onCancel?: () => void;
}) {
  const { run } = useLive();
  const [title, setTitle] = useState("");
  const [note, setNote] = useState("");
  const [date, setDate] = useState(defaults?.date ?? todayIso());
  const [time, setTime] = useState("");
  const [priority, setPriority] = useState(0);
  const [stage, setStageV] = useState<Stage>("todo");
  const [folder, setFolder] = useState(defaults?.folder_id ?? "");
  const [tags, setTags] = useState<string[]>([]);
  const [minutes, setMinutes] = useState("25");
  const [ai, setAi] = useState(true);
  const create = async () => {
    const name = title.trim();
    if (!name) return;
    const len = Math.max(1, Math.min(480, Math.round(Number(minutes)) || 25));
    const made = await run(() => api.newTask({
      title: name, target_date: date, start_hhmm: time || null, note: note.trim() || undefined, priority,
      folder_id: folder || null, tags: tags.length ? tags : undefined, board: stage === "done" ? undefined : stage,
      // without steps PIP asks Kimi for concrete ones; otherwise the task's name is its one step until you add some
      steps: ai ? undefined : [{ title: name, duration_min: len }],
    }));
    if (made) {
      if (stage === "done") await api.patchTask(made.id, { status: "COMPLETED" });
      onMade(made.id);
    }
  };
  return (
    <form aria-label="New task" className="space-y-3" onSubmit={(e) => { e.preventDefault(); void create(); }}>
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-base font-bold">New task</h2>
        {onCancel && <Button size="sm" variant="ghost" type="button" onClick={onCancel}>Cancel</Button>}
      </div>
      <div><Label htmlFor="nt-title">Name</Label>
        <Input id="nt-title" autoFocus value={title} maxLength={120} onChange={(e) => setTitle(e.target.value)} placeholder="What needs doing?" /></div>
      <div><Label htmlFor="nt-note">Description</Label>
        <Textarea id="nt-note" value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} className="min-h-20"
          placeholder="Details, links, what done looks like…" /></div>
      <div><Label>Status</Label><StageSwitch value={stage} onChange={setStageV} /></div>
      <div className="grid grid-cols-2 gap-2">
        <div><Label htmlFor="nt-date">Date</Label><Input id="nt-date" type="date" value={date} onChange={(e) => setDate(e.target.value)} /></div>
        <div><Label htmlFor="nt-time">Time</Label><Input id="nt-time" type="time" value={time} onChange={(e) => setTime(e.target.value)} /></div>
      </div>
      <div className="grid grid-cols-2 gap-2">
        <div><Label htmlFor="nt-prio">Importance</Label>
          <Select id="nt-prio" value={priority} onChange={(e) => setPriority(Number(e.target.value))}>
            {PRIORITIES.map((p, i) => <option key={p} value={i}>{p}</option>)}</Select></div>
        <div><Label htmlFor="nt-folder">Folder</Label><FolderSelect id="nt-folder" value={folder} folders={folders} onChange={setFolder} /></div>
      </div>
      <div><Label htmlFor="nt-tags">Tags</Label><TagEditor id="nt-tags" value={tags} onChange={setTags} all={allTags} /></div>
      <fieldset className="rounded-[10px] bg-paper-2 px-3 py-2">
        <legend className="sr-only">Steps</legend>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" aria-label="Break into steps with AI" checked={ai} onChange={(e) => setAi(e.target.checked)} />
          <span><Sparkles size={13} className="mr-1 inline text-muted" aria-hidden />Break into steps with AI</span></label>
        {!ai && <label className="mt-2 flex items-center gap-2 text-xs text-muted">One step of
          <input type="number" min={1} max={480} value={minutes} onChange={(e) => setMinutes(e.target.value)} aria-label="Minutes"
            className="tabular h-7 w-14 rounded-[8px] border border-line-strong bg-surface px-1 text-right font-mono text-xs text-ink" />
          min (add your own steps after)</label>}
      </fieldset>
      <Button type="submit" variant="primary" className="w-full" disabled={!title.trim()}><Plus size={16} aria-hidden /> Create task</Button>
    </form>
  );
}

export function TaskEditor({ task, folders, allTags, notes, onOpenTask, onClose }: {
  task: Task; folders: Folder[]; allTags: Tag[]; notes: NoteBrief[]; onOpenTask: (id: string) => void; onClose: () => void;
}) {
  const { state, run } = useLive();
  const nav = useNavigate();
  const [note, setNote] = useState(task.note ?? "");
  const [related, setRelated] = useState<TaskRelated | null>(null);
  const [linkPick, setLinkPick] = useState("");
  const tags = useMemo(() => (task.tags ?? []).map((t) => t.name), [task.tags]);
  const stage = stageOf(task);
  const rev = state?.revision;
  useEffect(() => {
    let alive = true;
    api.taskRelated(task.id).then((r) => { if (alive) setRelated(r); }).catch(() => undefined);
    return () => { alive = false; };
  }, [task.id, rev, task.tags]);
  const patch = (body: Parameters<typeof api.patchTask>[1]) => run(() => api.patchTask(task.id, body));
  const toggleDay = (code: string) => {
    const cur = new Set((task.rrule_days || "").split(",").filter(Boolean));
    if (cur.has(code)) cur.delete(code); else cur.add(code);
    void patch({ rrule_days: DAYS.filter((d) => cur.has(d)).join(",") });
  };
  const inFocus = state?.active_task?.id === task.id;
  const linkedIds = new Set((related?.notes ?? []).filter((n) => n.linked).map((n) => n.id));
  const linkable = notes.filter((n) => !linkedIds.has(n.id));
  return (
    <div className="space-y-4" aria-label={`Task: ${task.title}`}>
      <div className="flex items-start gap-2">
        <h2 className="min-w-0 flex-1 text-lg font-bold leading-snug">
          <EditableText value={task.title} label="Task name" className="px-1" onSave={(v) => void patch({ title: v })} /></h2>
        <Button size="icon" variant="ghost" aria-label="Close the task" title="Close" onClick={onClose}><X size={16} aria-hidden /></Button>
      </div>
      <div className="-mt-2 flex flex-wrap items-center gap-1.5 px-1">
        <SourcePill task={task} meetingTitle={related?.meeting?.title} />
        {inFocus && <Pill kind="focus" />}
        {task.rrule_days && <Pill kind="repeat" />}
      </div>

      <StageSwitch value={stage} onChange={(s) => void run(() => setStage(task, s))} />

      <div className="flex flex-wrap gap-2">
        {!inFocus && stage !== "done" && <Button size="sm" variant="primary" onClick={async () => { await focusItem(run, { kind: "task", id: task.id }); nav("/focus"); }}>
          <Play size={14} aria-hidden /> Focus on it</Button>}
        {stage !== "done" && <Button size="sm" title="Kimi breaks the open steps into small ones"
          disabled={inFocus && state?.timer.state === "RUNNING"} onClick={() => void breakDown(run, task.id, task.title)}>
          <Sparkles size={14} aria-hidden /> Break into steps</Button>}
      </div>

      <div className="grid grid-cols-2 gap-2">
        <div><Label htmlFor="te-date">Date</Label>
          <Input id="te-date" type="date" key={`d${task.target_date}`} defaultValue={task.target_date}
            onChange={(e) => e.target.value && void patch({ target_date: e.target.value })} /></div>
        <div><Label htmlFor="te-time">Time</Label>
          <Input id="te-time" type="time" key={`t${task.start_hhmm}`} defaultValue={task.start_hhmm ?? ""}
            onBlur={(e) => e.target.value !== (task.start_hhmm ?? "") && void patch({ start_hhmm: e.target.value })} /></div>
      </div>
      {task.start_hhmm && <p className="-mt-2 flex items-center gap-1 px-1 text-xs text-muted"><CalendarClock size={12} aria-hidden />
        On the calendar for {task.block_min ?? task.steps.filter((s) => s.status !== "COMPLETED").reduce((n, s) => n + s.duration_min, 0)} min</p>}
      <div className="grid grid-cols-2 gap-2">
        <div><Label htmlFor="te-prio">Importance</Label>
          <Select id="te-prio" value={Math.min(3, task.priority)} onChange={(e) => void patch({ priority: Number(e.target.value) })}>
            {PRIORITIES.map((p, i) => <option key={p} value={i}>{p}</option>)}</Select></div>
        <div><Label htmlFor="te-folder">Folder</Label>
          <FolderSelect id="te-folder" value={task.folder_id ?? ""} folders={folders} onChange={(v) => void patch({ folder_id: v })} /></div>
      </div>
      <div><Label htmlFor="te-tags">Tags</Label>
        <TagEditor id="te-tags" value={tags} all={allTags} onChange={(names) => void run(() => api.setItemTags("task", task.id, names))} /></div>
      <div><Label htmlFor="te-note">Description</Label>
        <Textarea id="te-note" value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} className="min-h-24"
          placeholder="Details, links, what done looks like…" onBlur={() => note !== (task.note ?? "") && void patch({ note })} /></div>
      <div><Label>Repeats</Label>
        <div className="flex flex-wrap gap-1">
          {DAYS.map((d) => {
            const on = (task.rrule_days || "").split(",").includes(d);
            return <button key={d} type="button" aria-pressed={on} onClick={() => toggleDay(d)}
              className={cn("rounded-[var(--radius-tag)] px-2 py-1 text-xs font-semibold", on ? "bg-today-soft text-today" : "bg-paper-2 text-muted")}>{d}</button>;
          })}
        </div></div>

      <section aria-label="Steps">
        <Label>Steps</Label>
        <StepList task={task} activeId={inFocus ? state?.active_step_id ?? null : null} compact />
      </section>

      <section aria-label="Connected" className="space-y-2">
        <Label>Connected</Label>
        {related?.meeting && (
          <Link to={`/meetings?id=${related.meeting.id}`} className="flex items-center gap-2 rounded-[10px] bg-paper-2 px-3 py-2 text-sm hover:bg-accent-soft">
            <Users size={15} aria-hidden className="shrink-0 text-muted" />
            <span className="min-w-0 flex-1 truncate font-semibold">{related.meeting.title}</span>
            <span className="text-xs text-muted">recording + summary</span></Link>)}
        {(related?.notes ?? []).map((n) => (
          <div key={n.id} className="flex items-center gap-2 rounded-[10px] bg-paper-2 px-3 py-1.5 text-sm">
            <NotebookPen size={15} aria-hidden className="shrink-0 text-muted" />
            <Link to={`/notes/${n.id}`} className="min-w-0 flex-1 truncate hover:underline">{n.title}</Link>
            {n.linked ? <button type="button" aria-label={`Unlink ${n.title}`} title="Unlink this note"
              onClick={() => void run(() => api.unlink("task", task.id, "note", n.id))}
              className="grid h-6 w-6 place-items-center rounded-full text-muted hover:bg-line hover:text-ink"><X size={13} aria-hidden /></button>
              : <span className="text-xs text-muted" title="Shares a tag with this task">same tag</span>}
          </div>))}
        {(related?.tasks ?? []).map((t) => (
          <button key={t.id} type="button" onClick={() => onOpenTask(t.id)}
            className="flex w-full items-center gap-2 rounded-[10px] bg-paper-2 px-3 py-1.5 text-left text-sm hover:bg-accent-soft">
            <SquareCheck size={15} aria-hidden className="shrink-0 text-muted" />
            <span className={cn("min-w-0 flex-1 truncate", t.status === "COMPLETED" && "text-done line-through")}>{t.title}</span>
            <span className="text-xs text-muted">same tag</span></button>))}
        {linkable.length > 0 && (
          <div className="flex items-center gap-2">
            <Select aria-label="Link a note" value={linkPick} onChange={(e) => setLinkPick(e.target.value)} className="h-9 flex-1">
              <option value="">Link a note…</option>
              {linkable.map((n) => <option key={n.id} value={n.id}>{n.title}</option>)}
            </Select>
            <Button size="sm" disabled={!linkPick} onClick={() => { void run(() => api.link("task", task.id, "note", linkPick)); setLinkPick(""); }}>
              <Link2 size={14} aria-hidden /> Link</Button>
          </div>)}
        {!related?.meeting && !related?.notes.length && !related?.tasks.length && (
          <p className="text-xs text-muted">Nothing yet. Tags you share with notes and meetings connect them here.</p>)}
      </section>

      <div className="flex justify-end border-t border-line pt-3">
        <Button size="sm" variant="ghost" className="text-muted hover:text-danger" onClick={() => {
          if (window.confirm(`Delete “${task.title}” and its steps?`)) void run(() => api.deleteTask(task.id)).then(onClose);
        }}><Trash2 size={14} aria-hidden /> Delete task</Button>
      </div>
    </div>
  );
}
