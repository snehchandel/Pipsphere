import { Check, Folder as FolderIcon, ListChecks, Plus, Trash2, Users, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import { useLive } from "../api/live";
import type { Folder, Reminder, Tag } from "../api/types";
import { CreateBar } from "../components/CalendarCreate";
import { FolderSelect, TagEditor } from "../components/TaskPanel";
import { Button } from "../components/ui/button";
import { EditableText } from "../components/ui/editable";
import { Pill } from "../components/ui/pill";
import { Empty, Input, Label, Textarea } from "../components/ui/primitives";
import { ListRow } from "../components/ui/listrow";
import { Panel, PanelHeader, TopBar } from "../components/ui/shell";
import { deleteWithUndo, usePendingDeletes } from "../lib/toast";
import { KindIcon, MeetingPill } from "../components/ui/pill";
import { useMeetingSources } from "../lib/meetingSources";
import { meetingHref } from "../lib/links";
import { shortDay } from "../lib/taskView";
import { cn, todayIso } from "../lib/utils";
import { formatTime } from "../lib/format";
import { DateInput, IconButton, KindCheck, TimeInput } from "../components/ui/controls";

/* Reminders: their own home (docs/design_audit.md). The list in the Today page's language (Overdue, Today,
   Tomorrow, This week, Later, Done folded away) with the next reminder as the focus readout, and the editor on the
   right: name, date + time, note, tags, folder, done, make it a task, delete. ?open=<id> opens one, ?open=new a new
   one. */

function localDate(utc: string): string {
  const d = new Date(utc);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
function localHhmm(utc: string): string {
  const d = new Date(utc);
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}
function clock(utc: string): string {
  return formatTime(new Date(utc));
}
/** "From meeting 'Weekly sync' ..." (meetings/service.py) -> the meeting's name. */
function meetingOf(r: Reminder): string | undefined {
  const m = r.if_then_cue && /^From meeting '(.+?)'/.exec(r.if_then_cue);
  return m ? m[1] : undefined;
}

type Group = { key: string; label: string; items: Reminder[] };

function groupReminders(list: Reminder[], today: string): Group[] {
  const tomorrow = todayIso(1);
  const week = todayIso(7);
  const g: Record<string, Reminder[]> = { overdue: [], today: [], tomorrow: [], week: [], later: [] };
  for (const r of list) {
    if (r.done) continue;
    const d = localDate(r.due_utc);
    g[d < today ? "overdue" : d === today ? "today" : d === tomorrow ? "tomorrow" : d <= week ? "week" : "later"].push(r);
  }
  return [
    { key: "overdue", label: "Overdue", items: g.overdue }, { key: "today", label: "Today", items: g.today },
    { key: "tomorrow", label: "Tomorrow", items: g.tomorrow }, { key: "week", label: "This week", items: g.week },
    { key: "later", label: "Later", items: g.later },
  ];
}

function ReminderRow({ r, picked, folder, onOpen, showDay, lit = false }: {
  r: Reminder; picked: boolean; folder?: string; onOpen: () => void; showDay: boolean; lit?: boolean;
}) {
  const { run } = useLive();
  const sources = useMeetingSources();
  const nav = useNavigate();
  const done = !!r.done;
  const meeting = meetingOf(r);
  const toTask = async () => {
    const t = await run(() => api.reminderToTask(r.id, false));
    if (t) nav(`/tasks?open=${t.task_id}`);
  };
  const overdue = !done && localDate(r.due_utc) < todayIso();
  const srcMeeting = !!sources[r.id];
  return (
    <ListRow data-testid="reminder-row" selected={picked} lit={lit} done={done}
      check={<KindIcon kind="reminder" />}
      tick={<KindCheck kind="reminder" checked={done} label={done ? `Mark ${r.title} not done` : `Mark ${r.title} done`}
        onChange={() => void run(() => api.patchReminder(r.id, { done: !done }))} />}
      title={<>{r.title}{r.note && <span className="ml-2 text-xs font-normal text-muted">{r.note.split("\n")[0]}</span>}</>}
      titleText={r.note ? `${r.title}\n${r.note}` : r.title} onOpen={onOpen}
      tags={r.tags?.map((t) => t.name)}
      icons={[!!meeting && !srcMeeting && { icon: Users, label: `From the meeting ${meeting}` }, !!folder && { icon: FolderIcon, label: `Folder: ${folder}` }]}
      pills={<MeetingPill id={r.id} />}
      time={`${showDay ? `${shortDay(localDate(r.due_utc))} ` : ""}${clock(r.due_utc)}`} timeTone={overdue ? "danger" : undefined}
      actions={!done ? <IconButton label={`Make ${r.title} a task`} title="Make it a task on its day (the reminder is removed)"
        onClick={() => void toTask()}><ListChecks size={16} aria-hidden /></IconButton> : undefined} />
  );
}

function NewReminder({ folders, allTags, onMade, onCancel }: {
  folders: Folder[]; allTags: Tag[]; onMade: (id: string) => void; onCancel?: () => void;
}) {
  const { run } = useLive();
  const nextHour = `${String(Math.min(23, new Date().getHours() + 1)).padStart(2, "0")}:00`;
  const [title, setTitle] = useState("");
  const [date, setDate] = useState(todayIso());
  const [time, setTime] = useState(nextHour);
  const [note, setNote] = useState("");
  const [tags, setTags] = useState<string[]>([]);
  const [folder, setFolder] = useState("");
  const create = async () => {
    const name = title.trim();
    if (!name) return;
    const r = await run(() => api.addReminder(name, `${date}T${time || "09:00"}`,
      { note: note.trim() || undefined, tags: tags.length ? tags : undefined }));
    if (!r) return;
    if (folder) await run(() => api.patchReminder(r.id, { folder_id: folder }));
    onMade(r.id);
  };
  return (
    <form aria-label="New reminder" className="space-y-3" onSubmit={(e) => { e.preventDefault(); void create(); }}>
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-lg font-bold">New reminder</h2>
        {onCancel && <Button size="sm" variant="ghost" type="button" onClick={onCancel}>Cancel</Button>}
      </div>
      <div><Label htmlFor="nr-title">Name</Label>
        <Input id="nr-title" autoFocus value={title} maxLength={64} onChange={(e) => setTitle(e.target.value)} placeholder="What should Pipsphere remind you of?" /></div>
      <div className="grid grid-cols-2 gap-2">
        <div><Label htmlFor="nr-date">Date</Label><DateInput id="nr-date" value={date} onChange={(e) => setDate(e.target.value)} /></div>
        <div><Label htmlFor="nr-time">Time</Label><TimeInput id="nr-time" value={time} onChange={(e) => setTime(e.target.value)} /></div>
      </div>
      <div><Label htmlFor="nr-note">Note</Label>
        <Textarea id="nr-note" value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} className="min-h-20"
          placeholder="Details, what to bring…" /></div>
      <div><Label htmlFor="nr-tags">Tags</Label><TagEditor id="nr-tags" value={tags} onChange={setTags} all={allTags} /></div>
      <div><Label htmlFor="nr-folder">Folder</Label><FolderSelect id="nr-folder" value={folder} folders={folders} onChange={setFolder} /></div>
      <Button type="submit" variant="secondary" className="w-full" disabled={!title.trim()}><Plus size={18} aria-hidden /> Create reminder</Button>
    </form>
  );
}

function ReminderEditor({ r, folders, allTags, onClose }: { r: Reminder; folders: Folder[]; allTags: Tag[]; onClose: () => void }) {
  const { run } = useLive();
  const nav = useNavigate();
  const [note, setNote] = useState(r.note ?? "");
  const date = localDate(r.due_utc);
  const hhmm = localHhmm(r.due_utc);
  const meeting = meetingOf(r);
  const done = !!r.done;
  const move = (d: string, t: string) => { if (d && (d !== date || t !== hhmm)) void run(() => api.patchReminder(r.id, { due_local: `${d}T${t || "09:00"}` })); };
  return (
    <div className="space-y-4" aria-label={`Reminder: ${r.title}`}>
      <div className="flex items-start gap-2">
        <h2 className="min-w-0 flex-1 text-lg font-bold leading-snug">
          <EditableText value={r.title} label="Reminder name" maxLength={64} className="px-1"
            onSave={(v) => void run(() => api.patchReminder(r.id, { title: v }))} /></h2>
        <Button size="icon" variant="ghost" aria-label="Close the reminder" title="Close" onClick={onClose}><X size={18} aria-hidden /></Button>
      </div>
      <div className="-mt-2 flex flex-wrap items-center gap-1.5 px-1">
        <Pill kind="reminder" />
        {meeting && <Pill kind="meeting" className="max-w-[16rem]" title={`Open the meeting ${meeting}`} to={meetingHref(null, meeting)}>{meeting}</Pill>}
        {done && <Pill kind="neutral" icon={false}>Done</Pill>}
      </div>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant={done ? "outline" : "secondary"} onClick={() => void run(() => api.patchReminder(r.id, { done: !done }))}>
          <Check size={16} aria-hidden /> {done ? "Mark not done" : "Mark done"}</Button>
        {!done && <Button size="sm" title="It becomes a task on its day (the reminder is removed)" onClick={async () => {
          const t = await run(() => api.reminderToTask(r.id, false));
          if (t) nav(`/tasks?open=${t.task_id}`);
        }}><ListChecks size={16} aria-hidden /> Make it a task</Button>}
      </div>
      <div className="grid grid-cols-2 gap-2">
        <div><Label htmlFor="re-date">Date</Label>
          <DateInput id="re-date" key={`d${date}`} defaultValue={date} onChange={(e) => move(e.target.value, hhmm)} /></div>
        <div><Label htmlFor="re-time">Time</Label>
          <TimeInput id="re-time" key={`t${hhmm}`} defaultValue={hhmm} onBlur={(e) => move(date, e.target.value)} /></div>
      </div>
      <div><Label htmlFor="re-note">Note</Label>
        <Textarea id="re-note" value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} className="min-h-24"
          placeholder="Details, what to bring…" onBlur={() => note !== (r.note ?? "") && void run(() => api.patchReminder(r.id, { note }))} /></div>
      <div><Label htmlFor="re-tags">Tags</Label>
        <TagEditor id="re-tags" value={(r.tags ?? []).map((t) => t.name)} all={allTags}
          onChange={(names) => void run(() => api.setItemTags("reminder", r.id, names))} /></div>
      <div><Label htmlFor="re-folder">Folder</Label>
        <FolderSelect id="re-folder" value={r.folder_id ?? ""} folders={folders}
          onChange={(v) => void run(() => api.patchReminder(r.id, { folder_id: v }))} /></div>
      {r.if_then_cue && !meeting && <p className="px-1 text-xs text-muted">Cue: {r.if_then_cue}</p>}
      <div className="flex items-center justify-between border-t border-line pt-3">
        <Button size="sm" variant="ghost" onClick={() => nav(`/calendar?date=${date}&item=${r.id}`)}>Show on the calendar</Button>
        <Button size="sm" variant="ghost" className="text-muted hover:text-danger" onClick={() => {
          deleteWithUndo(`reminder:${r.id}`, `Deleted “${r.title}”`, () => run(() => api.deleteReminder(r.id)));
          onClose();
        }}><Trash2 size={16} aria-hidden /> Delete</Button>
      </div>
    </div>
  );
}

export default function RemindersView() {
  const { state } = useLive();
  const [params, setParams] = useSearchParams();
  const [list, setList] = useState<Reminder[] | null>(null);
  const [folders, setFolders] = useState<Folder[]>([]);
  const [allTags, setAllTags] = useState<Tag[]>([]);
  const [showDone, setShowDone] = useState(false);
  const [hiddenFor, setHiddenFor] = useState<string | null>(null);  // "Hide done" pressed while this done reminder was open
  const [formKey, setFormKey] = useState(0);  // a new key = a fresh, empty New reminder form
  const [now, setNow] = useState(() => Date.now());
  const nav = useNavigate();
  const openId = params.get("open");
  const open = useCallback((id: string | null) => setParams(id ? { open: id } : {}, { replace: true }), [setParams]);
  const load = useCallback(() => {
    api.reminders().then(setList).catch(() => undefined);
    api.folders().then((r) => setFolders(r.folders)).catch(() => undefined);
    api.tags().then((r) => setAllTags(r.tags)).catch(() => undefined);
  }, []);
  useEffect(() => { load(); }, [load, state?.revision]);
  useEffect(() => { const t = window.setInterval(() => setNow(Date.now()), 30_000); return () => window.clearInterval(t); }, []);
  const today = todayIso();
  const pending = usePendingDeletes();
  const shownList = useMemo(() => (list ?? []).filter((r) => !pending.has(`reminder:${r.id}`)), [list, pending]);
  const groups = useMemo(() => groupReminders(shownList, today), [shownList, today]);
  const done = useMemo(() => shownList.filter((r) => r.done).sort((a, b) => b.due_utc.localeCompare(a.due_utc)), [shownList]);
  const next = useMemo(() => (list ?? []).filter((r) => !r.done && new Date(r.due_utc).getTime() >= now)
    .sort((a, b) => a.due_utc.localeCompare(b.due_utc))[0], [list, now]);
  const picked = openId && openId !== "new" ? (list ?? []).find((r) => r.id === openId) ?? null : null;
  // an item opened from elsewhere that is done shows the done list too, until "Hide done" is pressed
  const doneShown = showDone || (!!picked?.done && hiddenFor !== openId);
  const folderName = (id?: string | null) => (id ? folders.find((f) => f.id === id)?.name : undefined);
  const openCount = (list ?? []).filter((r) => !r.done).length;
  return (
    <>
      <TopBar title="Reminders" meta={list ? `${openCount} open` : undefined} tip="Pipsphere says each reminder out loud when it is due."
        primary={<CreateBar kinds={["reminder", "event", "task", "alarm"]}
          onPick={(k) => { if (k === "reminder") { open("new"); window.setTimeout(() => document.getElementById("nr-title")?.focus(), 20); } else nav(`/calendar?new=${k}`); }} />} />
      <div className={cn("grid items-start gap-3", openId && "xl:grid-cols-[minmax(0,1fr)_380px]")}>
        <div className="min-w-0">
        <Panel list aria-label="Reminder list" className="gap-2">
          {list && openCount === 0 && <Empty>{list.length ? "Every reminder is done. Nice and quiet." : "No reminders yet. Make one here, in a brain dump or on the Calendar."}</Empty>}
          {groups.filter((g) => g.items.length > 0).map((g) => (
            <section key={g.key} aria-label={g.label}>
              <PanelHeader title={g.label} count={g.items.length} />
              <ul>
                {g.items.map((r) => <ReminderRow key={r.id} r={r} picked={openId === r.id} folder={folderName(r.folder_id)}
                  showDay={g.key !== "today" && g.key !== "tomorrow"} onOpen={() => open(r.id)} lit={next?.id === r.id} />)}
              </ul>
            </section>))}
          {done.length > 0 && (
            <section aria-label="Done">
              <button type="button" aria-expanded={doneShown} onClick={() => { if (doneShown) { setShowDone(false); setHiddenFor(openId); } else setShowDone(true); }}
                className="h-7 cursor-pointer px-2 text-xs font-semibold text-muted hover:text-ink">{doneShown ? "Hide" : "Show"} done ({done.length})</button>
              {doneShown && <ul>
                {done.slice(0, 50).map((r) => <ReminderRow key={r.id} r={r} picked={openId === r.id} folder={folderName(r.folder_id)}
                  showDay onOpen={() => open(r.id)} />)}</ul>}
            </section>)}
        </Panel>
        </div>
        {openId && <Panel aria-label="Reminder details" className="scroll-soft p-4 xl:sticky xl:top-0 xl:max-h-[calc(100vh-4.5rem)] xl:overflow-y-auto">
          {picked ? <ReminderEditor key={picked.id} r={picked} folders={folders} allTags={allTags} onClose={() => open(null)} />
            : openId && openId !== "new" && list ? <div className="space-y-3"><Empty>That reminder is gone.</Empty>
              <Button size="sm" onClick={() => open(null)}>New reminder</Button></div>
            : <NewReminder key={formKey} folders={folders} allTags={allTags}
                onMade={(id) => { setFormKey((k) => k + 1); load(); open(id); }}
                onCancel={() => { setFormKey((k) => k + 1); open(null); }} />}
        </Panel>}
      </div>
    </>
  );
}
