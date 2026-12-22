import { FolderOpen, HardDrive } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import { useLive } from "../api/live";
import type { MeetingSettings } from "../api/types";
import { Button } from "./ui/button";
import { Card, CardTitle, Input, Label } from "./ui/primitives";
import { Checkbox } from "./ui/controls";
import { FILES } from "../lib/platform";

/* Settings > Meetings: where meeting recordings are kept (a bigger drive, a synced folder...). New recordings go
   there; the ones already made can move along. */
export function RecordingsFolderCard() {
  const { run } = useLive();
  const [m, setM] = useState<MeetingSettings | null>(null);
  const [path, setPath] = useState("");
  const [move, setMove] = useState(true);
  const [note, setNote] = useState("");
  const load = useCallback(() => { void api.meetingSettings().then((r) => { setM(r); setPath(r.recordings_dir); }).catch(() => undefined); }, []);
  useEffect(() => { load(); }, [load]);
  if (!m) return null;
  const save = async (dir: string) => {
    const r = await run(() => api.setMeetingSettings({ recordings_dir: dir, move_existing: move }));
    if (r) { setM(r); setPath(r.recordings_dir); setNote(move ? "Saved. Your recordings were moved there." : "Saved. New recordings go there."); }
  };
  const changed = path.trim() !== m.recordings_dir;
  return (
    <Card aria-label="Recordings folder">
      <CardTitle><span className="inline-flex items-center gap-2"><HardDrive size={18} aria-hidden /> Where recordings are kept</span></CardTitle>
      <p className="mb-3 text-sm text-muted">Meeting audio is saved as WAV files here (about 115 MB per hour). Pick a bigger drive if this one fills up.</p>
      <Label htmlFor="rec-dir">Folder</Label>
      <div className="flex flex-wrap gap-2">
        <Input id="rec-dir" value={path} className="min-w-64 flex-1 font-mono text-xs" onChange={(e) => setPath(e.target.value)} />
        {m.can_pick_folder && <Button onClick={async () => {
          const r = await run(() => api.pickFolder(path));
          if (r?.path) setPath(r.path);
        }}>Choose…</Button>}
        <Button variant="ghost" onClick={() => void run(() => api.openFolder())} title={`Show it in ${FILES}`}><FolderOpen size={16} aria-hidden /> Open</Button>
      </div>
      <label className="mt-2 flex items-center gap-2 text-sm">
        <Checkbox label="Also move the recordings I already have" checked={move} onChange={(checked: boolean) => setMove(checked)} />
        Also move the recordings I already have</label>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button variant="secondary" disabled={!changed || !path.trim()} onClick={() => void save(path.trim())}>Save</Button>
        {m.recordings_dir_custom && <Button onClick={() => void save("")}>Back to the default folder</Button>}
      </div>
      {note && <p role="status" className="mt-2 text-sm text-ok">{note}</p>}
      {!m.recordings_dir_custom && <p className="mt-2 text-xs text-muted">Default: inside Pipsphere's data folder.</p>}
    </Card>
  );
}
