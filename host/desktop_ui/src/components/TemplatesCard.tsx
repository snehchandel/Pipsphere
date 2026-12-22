import { LayoutTemplate, Plus, Trash2, X } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import { useLive } from "../api/live";
import type { SummaryTemplate, TemplateSection } from "../api/types";
import { Button } from "./ui/button";
import { Dialog } from "./ui/dialog";
import { Badge, Card, CardTitle, Input, Label, Select, Textarea } from "./ui/primitives";

/* Summary formats: which one new meetings get, the built-ins (PIP standard first), and the user's own. Action items,
   decisions and topics are always made too - a format only changes what the summary shows. */

const EMPTY: TemplateSection = { title: "", instruction: "", format: "list" };

function Editor({ open, onOpenChange, onSaved }: { open: boolean; onOpenChange: (o: boolean) => void; onSaved: () => void }) {
  const { run } = useLive();
  const [name, setName] = useState("");
  const [desc, setDesc] = useState("");
  const [secs, setSecs] = useState<TemplateSection[]>([{ ...EMPTY }]);
  const close = () => { onOpenChange(false); setName(""); setDesc(""); setSecs([{ ...EMPTY }]); };
  const set = (i: number, patch: Partial<TemplateSection>) => setSecs((s) => s.map((x, j) => (j === i ? { ...x, ...patch } : x)));
  const valid = name.trim().length >= 2 && secs.every((s) => s.title.trim().length >= 2 && s.instruction.trim().length >= 5);
  return (
    <Dialog open={open} onOpenChange={(o) => { if (o) onOpenChange(true); else close(); }} title="New summary format"
      description="Name the sections you want and say in a sentence what goes in each. Pipsphere fills them from the meeting.">
      <div className="max-h-[65vh] space-y-3 overflow-y-auto pr-1">
        <div><Label htmlFor="tpl-name">Name</Label><Input id="tpl-name" value={name} placeholder="e.g. Board meeting" onChange={(e) => setName(e.target.value)} /></div>
        <div><Label htmlFor="tpl-desc">When to use it <span className="normal-case">(optional)</span></Label>
          <Input id="tpl-desc" value={desc} onChange={(e) => setDesc(e.target.value)} /></div>
        {secs.map((s, i) => (
          <div key={i} className="space-y-2 rounded-xl bg-paper-2 p-3">
            <div className="flex gap-2">
              <Input aria-label={`Section ${i + 1} title`} value={s.title} placeholder="Section title, e.g. Votes" onChange={(e) => set(i, { title: e.target.value })} />
              <Select aria-label={`Section ${i + 1} layout`} value={s.format} className="w-32" onChange={(e) => set(i, { format: e.target.value as TemplateSection["format"] })}>
                <option value="list">List</option><option value="paragraph">Paragraph</option></Select>
              {secs.length > 1 && <Button size="icon" variant="ghost" aria-label="Remove section" onClick={() => setSecs((x) => x.filter((_, j) => j !== i))}><X size={16} /></Button>}
            </div>
            <Textarea aria-label={`Section ${i + 1} instruction`} value={s.instruction} className="min-h-14"
              placeholder="What goes here, e.g. Every vote taken, with the result." onChange={(e) => set(i, { instruction: e.target.value })} />
          </div>))}
        {secs.length < 10 && <Button size="sm" onClick={() => setSecs((x) => [...x, { ...EMPTY }])}><Plus size={15} aria-hidden /> Add a section</Button>}
      </div>
      <div className="mt-4 flex justify-end gap-2">
        <Button onClick={close}>Cancel</Button>
        <Button variant="secondary" disabled={!valid} onClick={async () => {
          const r = await run(() => api.saveTemplate({ name: name.trim(), description: desc.trim(), sections: secs.map((s) => ({ ...s, title: s.title.trim(), instruction: s.instruction.trim() })) }));
          if (r) { close(); onSaved(); }
        }}>Save</Button>
      </div>
    </Dialog>
  );
}

export function TemplatesCard() {
  const { run } = useLive();
  const [list, setList] = useState<SummaryTemplate[]>([]);
  const [def, setDef] = useState("pip");
  const [edit, setEdit] = useState(false);
  const load = useCallback(() => {
    void api.templates().then((r) => { setList(r.templates); setDef(r.default); }).catch(() => undefined);
  }, []);
  useEffect(() => { load(); }, [load]);
  return (
    <Card aria-label="Summary formats">
      <CardTitle aside={<Button size="sm" onClick={() => setEdit(true)}><Plus size={15} aria-hidden /> New format</Button>}>
        <span className="inline-flex items-center gap-2"><LayoutTemplate size={18} aria-hidden /> Summary formats</span></CardTitle>
      <Label htmlFor="tpl-default">New meetings get</Label>
      <Select id="tpl-default" value={def} onChange={async (e) => {
        const v = e.target.value;
        const r = await run(() => api.setMeetingSettings({ summary_template: v }));
        if (r) setDef(r.summary_template);
      }}>{list.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}</Select>
      <p className="mt-1 text-xs text-muted">You can switch any meeting to another format on its Summary tab. Action items, decisions and the calendar work the same in every format.</p>
      <ul className="mt-3 space-y-1.5">{list.map((t) => (
        <li key={t.id} className="flex items-start gap-2 text-sm">
          <div className="min-w-0 flex-1"><span className="font-semibold">{t.name}</span> {t.builtin ? null : <Badge tone="ok">yours</Badge>}
            <span className="block text-xs text-muted">{t.description || t.sections.map((s) => s.title).join(" · ")}</span></div>
          {!t.builtin && <Button size="sm" variant="ghost" aria-label={`Delete ${t.name}`} onClick={async () => { await run(() => api.deleteTemplate(t.id)); load(); }}>
            <Trash2 size={15} aria-hidden /></Button>}
        </li>))}</ul>
      <Editor open={edit} onOpenChange={setEdit} onSaved={load} />
    </Card>
  );
}
