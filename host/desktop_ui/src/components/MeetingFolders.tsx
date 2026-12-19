import { FolderInput } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import { useLive } from "../api/live";
import type { Folder, MeetingListItem } from "../api/types";
import { inMeetingFolder, NO_FOLDER, setMeetingFolder } from "../lib/meetingFolder";
import { toast } from "../lib/toast";
import { shortDay } from "../lib/taskView";
import { Button } from "./ui/button";
import { Checkbox, IconButton } from "./ui/controls";
import { Dialog } from "./ui/dialog";
import { Input, Label, Select } from "./ui/primitives";

/* Meetings in folders (ADR-076): the picker over the list, and a dialog that files many meetings at once. The folders
   are the ones notes, tasks and reminders use. */

const NEW = "__new";

/** Folder of one meeting or many: a folder, none, or a new one named right here. */
function FolderField({ id, value, folders, name, onValue, onName }: {
  id: string; value: string; folders: Folder[]; name: string; onValue: (v: string) => void; onName: (v: string) => void;
}) {
  return (
    <div className="space-y-2">
      <Label htmlFor={id}>Move to</Label>
      <Select id={id} aria-label="Move to" value={value} placeholder="Pick a folder" onChange={(e) => onValue(e.target.value)}>
        {folders.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
        <option value={NO_FOLDER}>No folder</option>
        <option value={NEW}>New folder…</option>
      </Select>
      {value === NEW && <Input aria-label="Name of the new folder" placeholder="Work, Personal…" maxLength={48} value={name} autoFocus
        onChange={(e) => onName(e.target.value)} />}
    </div>
  );
}

export function FileMeetingsDialog({ open, onOpenChange, meetings, folders, folder, onDone }: {
  open: boolean; onOpenChange: (o: boolean) => void; meetings: MeetingListItem[]; folders: Folder[]; folder: string; onDone: () => void;
}) {
  const { run } = useLive();
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [to, setTo] = useState("");
  const [name, setName] = useState("");
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const shown = meetings.filter((m) => inMeetingFolder(m, folder) && m.title.toLowerCase().includes(q.trim().toLowerCase()));
  const all = shown.length > 0 && shown.every((m) => picked.has(m.id));
  const flip = (ids: string[], on: boolean) => setPicked((p) => {
    const n = new Set(p);
    for (const i of ids) { if (on) n.add(i); else n.delete(i); }
    return n;
  });
  const close = () => { setPicked(new Set()); setTo(""); setName(""); setQ(""); onOpenChange(false); };
  const ready = picked.size > 0 && (to === NEW ? name.trim().length > 0 : !!to);
  const move = async () => {
    setBusy(true);
    const r = await run(async () => {
      const dest = to === NEW ? await api.newFolder(name.trim()) : folders.find((f) => f.id === to);
      const moved = await api.moveMeetings([...picked], dest?.id ?? null);
      return { n: moved.moved, name: dest?.name };
    });
    setBusy(false);
    if (!r) return;
    toast(`${r.n} meeting${r.n === 1 ? "" : "s"} ${r.name ? `moved to ${r.name}` : "taken out of their folder"}`, { tone: "ok" });
    onDone();
    close();
  };
  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o) close(); }} title="Move meetings to a folder"
      description="Keep work and personal meetings apart. With a folder open, the list, search and Ask only use its meetings.">
      <div className="space-y-3">
        <Input aria-label="Filter the meetings by title" placeholder="Filter by title…" value={q} onChange={(e) => setQ(e.target.value)} />
        <Checkbox checked={all} disabled={!shown.length} onChange={(on) => flip(shown.map((m) => m.id), on)}>All {shown.length} shown</Checkbox>
        <ul aria-label="Meetings to move" className="scroll-soft max-h-[36vh] space-y-1 overflow-y-auto rounded-row border border-line p-2">
          {shown.map((m) => (
            <li key={m.id}><Checkbox className="w-full min-w-0" checked={picked.has(m.id)} onChange={(on) => flip([m.id], on)}>
              {m.title} <span className="text-xs text-muted">{shortDay(new Date(m.started_at).toLocaleDateString("en-CA"))}</span></Checkbox></li>))}
        </ul>
        <FolderField id="mf-to" value={to} folders={folders} name={name} onValue={setTo} onName={setName} />
        <div className="flex justify-end gap-2">
          <Button onClick={close}>Cancel</Button>
          <Button variant="primary" disabled={!ready || busy} onClick={() => void move()}>Move {picked.size || ""}</Button>
        </div>
      </div>
    </Dialog>
  );
}

/** Which meetings the page shows and asks: all, one folder, or those in none. */
export function MeetingFolderPicker({ folder, folders, meetings, onFile }: {
  folder: string; folders: Folder[]; meetings: MeetingListItem[]; onFile: () => void;
}) {
  const count = (f: string) => meetings.filter((m) => inMeetingFolder(m, f)).length;
  return (
    <div className="flex items-center gap-1">
      <Select aria-label="Folder of meetings" value={folder} className="min-w-0 flex-1 font-medium" onChange={(e) => setMeetingFolder(e.target.value)}>
        <option value="">{`All meetings (${meetings.length})`}</option>
        {folders.map((f) => <option key={f.id} value={f.id}>{`${f.name} (${count(f.id)})`}</option>)}
        <option value={NO_FOLDER}>{`No folder (${count(NO_FOLDER)})`}</option>
      </Select>
      <IconButton label="Move meetings to a folder" onClick={onFile}><FolderInput size={18} aria-hidden /></IconButton>
    </div>
  );
}
