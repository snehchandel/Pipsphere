import { Bell, Check, NotebookPen, Plus, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../api/client";
import { useLive } from "../api/live";
import type { Folder, FolderPage, Tag } from "../api/types";
import { NewTaskForm, SourcePill } from "../components/TaskPanel";
import { Button } from "../components/ui/button";
import { EditableText } from "../components/ui/editable";
import { Pill } from "../components/ui/pill";
import { Empty, FocusReadout, LitDot, SectionTitle, Sheet } from "../components/ui/primitives";
import { hrefOf } from "../lib/links";
import { shortDay, stageOf } from "../lib/taskView";
import { cn, localTime, todayIso } from "../lib/utils";
import { TagChips } from "./TasksView";

/* A folder (sidebar): its tasks, notes and reminders in one place. A task opens on the Tasks page, a note in Notes,
   a reminder on its day in the Calendar. New tasks and notes made here go into the folder. */

function localDate(utc: string): string {
  const d = new Date(utc);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

export default function FolderView() {
  const { id = "" } = useParams();
  const nav = useNavigate();
  const { state, run } = useLive();
  const [page, setPage] = useState<FolderPage | null>(null);
  const [missing, setMissing] = useState(false);
  const [folders, setFolders] = useState<Folder[]>([]);
  const [allTags, setAllTags] = useState<Tag[]>([]);
  const [adding, setAdding] = useState(false);
  const load = useCallback(() => {
    api.folder(id).then((p) => { setPage(p); setMissing(false); }).catch(() => setMissing(true));
    api.folders().then((r) => setFolders(r.folders)).catch(() => undefined);
    api.tags().then((r) => setAllTags(r.tags)).catch(() => undefined);
  }, [id]);
  useEffect(() => { load(); }, [load, state?.revision]);

  if (missing) return <Empty>That folder is gone. Pick another one in the sidebar.</Empty>;
  if (!page) return null;
  const open = page.tasks.filter((t) => stageOf(t) !== "done");
  const done = page.tasks.filter((t) => stageOf(t) === "done");
  const today = todayIso();
  // the focus item: the open task due first (by day, then time; anytime after timed)
  const next = [...open].sort((x, y) => (x.target_date + (x.start_hhmm ?? "99")).localeCompare(y.target_date + (y.start_hhmm ?? "99")))[0];
  const openRem = page.reminders.filter((r) => !r.done).length;
  const newNote = async () => {
    const n = await run(() => api.createNote("Untitled", id));
    if (n) nav(`/notes/${n.id}`);
  };
  const remove = async () => {
    if (!window.confirm(`Delete the folder “${page.folder.name}”? Its tasks, notes and reminders stay, outside any folder.`)) return;
    await run(() => api.deleteFolder(id));
    nav("/tasks");
  };
  return (
    <>
      <header className="mb-5 flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0">
          <p className="text-sm text-muted">Folder</p>
          <h1 className="text-[28px] font-bold leading-tight text-ink">
            <EditableText value={page.folder.name} label="Folder name" maxLength={48}
              onSave={(v) => void run(() => api.renameFolder(id, v))} /></h1>
          <p className="mt-1 text-sm text-muted">{open.length} open task{open.length === 1 ? "" : "s"} · {page.notes.length} note{page.notes.length === 1 ? "" : "s"} · {openRem} reminder{openRem === 1 ? "" : "s"}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="primary" onClick={() => setAdding(true)}><Plus size={16} aria-hidden /> New task</Button>
          <Button onClick={() => void newNote()}><NotebookPen size={16} aria-hidden /> New note</Button>
          <Button variant="ghost" className="text-muted hover:text-danger" onClick={() => void remove()}><Trash2 size={16} aria-hidden /> Delete folder</Button>
        </div>
      </header>
      <div className={cn("grid items-start gap-3", adding && "xl:grid-cols-[minmax(0,1fr)_380px]")}>
        <div className="grid min-w-0 items-start gap-3 lg:grid-cols-2">
          <Sheet aria-label="Tasks" className="gap-5 lg:row-span-2">
            {next && <FocusReadout label="Next in this folder" title={next.title} onOpen={() => nav(hrefOf({ kind: "task", id: next.id }))}
              hero={next.start_hhmm ?? (next.target_date === today ? "Today" : shortDay(next.target_date))}
              caption={next.start_hhmm ? (next.target_date === today ? "Today" : shortDay(next.target_date)) : undefined}
              meter={page.tasks.length ? done.length / page.tasks.length : 0} meterTone="ok"
              meterLabel={`${done.length} of ${page.tasks.length} tasks in this folder done`} />}
            <div>
              <SectionTitle title="Tasks" count={open.length} />
              {page.tasks.length === 0 && <Empty>No tasks in this folder yet.</Empty>}
              <ul className="space-y-0.5">
                {[...open, ...done.slice(0, 10)].map((t) => {
                  const isDone = stageOf(t) === "done";
                  const lit = t.id === next?.id;
                  return (
                    <li key={t.id}>
                      <Link to={hrefOf({ kind: "task", id: t.id })} data-testid="folder-task"
                        className="flex items-start gap-3 rounded-[10px] px-2 py-2 hover:bg-paper-2">
                        <span className={cn("mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-[5px] border-2",
                          isDone ? "border-ink bg-ink text-paper" : t.priority > 0 ? "border-today" : "border-tint-task-sub")} aria-hidden>
                          {isDone && <Check size={12} strokeWidth={3} />}</span>
                        <span className="min-w-0 flex-1">
                          <span className={cn("flex items-center gap-2 text-[15px] font-medium leading-snug text-ink [overflow-wrap:anywhere]",
                            isDone && "text-done line-through")}>{lit && <LitDot label="Next" />}{t.title}</span>
                          <span className={cn("mt-1 flex flex-wrap items-center gap-1.5 text-[13px] text-muted", isDone && "opacity-60")}>
                            <span className="tabular">{shortDay(t.target_date)}{t.start_hhmm ? ` · ${t.start_hhmm}` : ""}</span>
                            {t.priority > 0 && !isDone && <Pill kind="important" />}
                            <SourcePill task={t} />
                            <TagChips tags={t.tags} />
                          </span>
                        </span>
                      </Link>
                    </li>);
                })}
              </ul>
            </div>
          </Sheet>
          <Sheet aria-label="Notes">
            <SectionTitle title="Notes" count={page.notes.length} />
            {page.notes.length === 0 && <Empty>No notes here yet.</Empty>}
            <ul className="space-y-0.5">
              {page.notes.map((n) => (
                <li key={n.id}><Link to={hrefOf({ kind: "note", id: n.id })} className="flex items-center gap-3 rounded-[10px] px-2 py-2 hover:bg-paper-2">
                  <NotebookPen size={16} aria-hidden className="shrink-0 text-muted" />
                  <span className="min-w-0 flex-1 truncate text-[15px] font-medium text-ink">{n.title}</span>
                  <span className="tabular text-[13px] text-muted">{shortDay(n.updated_at.slice(0, 10))}</span></Link></li>))}
            </ul>
          </Sheet>
          <Sheet aria-label="Reminders">
            <SectionTitle title="Reminders" count={openRem} />
            {page.reminders.length === 0 && <Empty>No reminders here. Pick this folder in a reminder's details.</Empty>}
            <ul className="space-y-0.5">
              {page.reminders.map((r) => (
                <li key={r.id}><Link to={hrefOf({ kind: "reminder", id: r.id })} data-testid="folder-reminder"
                  className="flex items-center gap-3 rounded-[10px] px-2 py-2 hover:bg-paper-2">
                  <Bell size={16} aria-hidden className="shrink-0 text-tint-reminder-sub" />
                  <span className={cn("min-w-0 flex-1 truncate text-[15px] font-medium text-ink", r.done && "text-done line-through")}>{r.title}</span>
                  <span className="tabular text-[13px] text-muted">{shortDay(localDate(r.due_utc))} · {localTime(r.due_utc)}</span></Link></li>))}
            </ul>
          </Sheet>
        </div>
        {adding && (
          <aside aria-label="New task in this folder" className="rounded-[var(--radius-card)] bg-surface p-6">
            <NewTaskForm folders={folders} allTags={allTags} defaults={{ folder_id: id }}
              onMade={() => { setAdding(false); load(); }} onCancel={() => setAdding(false)} />
          </aside>)}
      </div>
    </>
  );
}
