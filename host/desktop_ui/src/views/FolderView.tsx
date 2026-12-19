import { Bell, Check, Mic, NotebookPen, Plus, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../api/client";
import { useLive } from "../api/live";
import type { Folder, FolderPage, Tag } from "../api/types";
import { NewTaskForm, SourcePill } from "../components/TaskPanel";
import { MeetingPill } from "../components/ui/pill";
import { Button } from "../components/ui/button";
import { EditableText } from "../components/ui/editable";
import { KindIcon } from "../components/ui/pill";
import { Empty, SectionTitle, Sheet } from "../components/ui/primitives";
import { IconButton } from "../components/ui/controls";
import { TopBar } from "../components/ui/shell";
import { hrefOf, meetingHref } from "../lib/links";
import { setMeetingFolder } from "../lib/meetingFolder";
import { shortDay, stageOf } from "../lib/taskView";
import { cn, localTime } from "../lib/utils";
import { TagChips } from "./TasksView";
import { formatTime } from "../lib/format";

/* A folder (sidebar): its tasks, notes, reminders and meetings in one place. A task opens on the Tasks page, a note in Notes,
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
  // the focus item: the open task due first (by day, then time; anytime after timed)
  const next = [...open].sort((x, y) => (x.target_date + (x.start_hhmm ?? "99")).localeCompare(y.target_date + (y.start_hhmm ?? "99")))[0];
  const openRem = page.reminders.filter((r) => !r.done).length;
  const newNote = async () => {
    const n = await run(() => api.createNote("Untitled", id));
    if (n) nav(`/notes/${n.id}`);
  };
  const remove = async () => {
    if (!window.confirm(`Delete the folder “${page.folder.name}”? Its tasks, notes, reminders and meetings stay, outside any folder.`)) return;
    await run(() => api.deleteFolder(id));
    nav("/tasks");
  };
  return (
    <>
      <TopBar title={<EditableText value={page.folder.name} label="Folder name" maxLength={48}
          onSave={(v) => void run(() => api.renameFolder(id, v))} />}
        meta={`${open.length} open task${open.length === 1 ? "" : "s"} · ${page.notes.length} note${page.notes.length === 1 ? "" : "s"} · ${openRem} reminder${openRem === 1 ? "" : "s"} · ${page.meetings.length} meeting${page.meetings.length === 1 ? "" : "s"}`}
        primary={<Button variant="primary" onClick={() => setAdding(true)}><Plus size={16} aria-hidden /> New task</Button>}>
        <Button variant="ghost" size="sm" onClick={() => void newNote()}><NotebookPen size={16} aria-hidden /> New note</Button>
        <IconButton label="Delete folder" onClick={() => void remove()}><Trash2 size={18} aria-hidden /></IconButton>
      </TopBar>
      <div className={cn("grid items-start gap-3", adding && "xl:grid-cols-[minmax(0,1fr)_380px]")}>
        <div className="grid min-w-0 items-start gap-3 lg:grid-cols-2">
          <Sheet aria-label="Tasks" className="gap-2 lg:row-span-2">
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
                        className={cn("flex items-start gap-2 rounded-row px-2 py-1.5 hover:bg-paper-2", lit && "lit")}>
                        <span className={cn("mt-0.5 grid h-4 w-4 shrink-0 place-items-center rounded-inner border",
                          isDone ? "border-ink bg-ink text-paper" : t.priority > 0 ? "border-today" : "border-tint-task-sub")} aria-hidden>
                          {isDone && <Check size={14} strokeWidth={3} />}</span>
                        <span className="min-w-0 flex-1">
                          <span className={cn("flex items-center gap-2 text-sm font-medium leading-snug text-ink [overflow-wrap:anywhere]",
                            isDone && "text-done line-through")}>{t.title}</span>
                          <span className={cn("mt-1 flex flex-wrap items-center gap-1.5 text-xs text-muted", isDone && "opacity-60")}>
                            <span className="tabular">{shortDay(t.target_date)}{t.start_hhmm ? ` · ${formatTime(t.start_hhmm)}` : ""}</span>
                            {t.priority > 0 && !isDone && <KindIcon kind="important" size={15} />}
                            {t.source === "meeting" ? <SourcePill task={t} /> : <><SourcePill task={t} /><MeetingPill id={t.id} /></>}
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
                <li key={n.id}><Link to={hrefOf({ kind: "note", id: n.id })} className="flex items-center gap-3 rounded-control px-2 py-2 hover:bg-paper-2">
                  <NotebookPen size={18} aria-hidden className="shrink-0 text-muted" />
                  <span className="min-w-0 flex-1 truncate text-sm font-medium text-ink">{n.title}</span>
                  <span className="tabular text-xs text-muted">{shortDay(n.updated_at.slice(0, 10))}</span></Link></li>))}
            </ul>
          </Sheet>
          <Sheet aria-label="Reminders">
            <SectionTitle title="Reminders" count={openRem} />
            {page.reminders.length === 0 && <Empty>No reminders here. Pick this folder in a reminder's details.</Empty>}
            <ul className="space-y-0.5">
              {page.reminders.map((r) => (
                <li key={r.id}><Link to={hrefOf({ kind: "reminder", id: r.id })} data-testid="folder-reminder"
                  className="flex items-center gap-3 rounded-control px-2 py-2 hover:bg-paper-2">
                  <Bell size={18} aria-hidden className="shrink-0 text-tint-reminder-sub" />
                  <span className={cn("min-w-0 flex-1 truncate text-sm font-medium text-ink", r.done && "text-done line-through")}>{r.title}</span>
                  <MeetingPill id={r.id} />
                  <span className="tabular text-xs text-muted">{shortDay(localDate(r.due_utc))} · {localTime(r.due_utc)}</span></Link></li>))}
            </ul>
          </Sheet>
          <Sheet aria-label="Meetings">
            <SectionTitle title="Meetings" count={page.meetings.length} aside={page.meetings.length > 0
              && <Button size="sm" variant="ghost" onClick={() => { setMeetingFolder(id); nav("/meetings"); }}>Open in Meetings</Button>} />
            {page.meetings.length === 0 && <Empty>No meetings here. On Meetings, press Move meetings to a folder.</Empty>}
            <ul className="space-y-0.5">
              {page.meetings.map((m) => (
                <li key={m.id}><Link to={meetingHref(m.id)} data-testid="folder-meeting"
                  className="flex items-center gap-3 rounded-control px-2 py-2 hover:bg-paper-2">
                  <Mic size={18} aria-hidden className="shrink-0 text-muted" />
                  <span className="min-w-0 flex-1 truncate text-sm font-medium text-ink">{m.title}</span>
                  <span className="tabular text-xs text-muted">{shortDay(localDate(m.started_at))}</span></Link></li>))}
            </ul>
          </Sheet>
        </div>
        {adding && (
          <aside aria-label="New task in this folder" className="rounded-panel bg-surface p-6">
            <NewTaskForm folders={folders} allTags={allTags} defaults={{ folder_id: id }}
              onMade={() => { setAdding(false); load(); }} onCancel={() => setAdding(false)} />
          </aside>)}
      </div>
    </>
  );
}
