import { CalendarDays, Check, RefreshCw, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import { useLive } from "../api/live";
import type { CalendarAccount } from "../api/types";
import { cn } from "../lib/utils";
import { Button } from "./ui/button";
import { Card, CardTitle } from "./ui/primitives";
import { Checkbox } from "./ui/controls";
import { PC } from "../lib/platform";

/* Settings -> Calendars: every connected calendar link or account, what is read from it, whether the app writes its own
   calendar there, how the last sync went, and Remove (asked twice: it forgets the password on this PC). */

function provider(a: CalendarAccount): string {
  return a.provider === "icloud" ? "iCloud" : a.provider === "google" ? "Google" : a.provider === "link" ? "Calendar link" : a.provider;
}

function synced(iso: string | null): string {
  if (!iso) return "Not synced yet";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (Number.isNaN(s)) return "Synced";
  return s < 90 ? "Synced just now" : s < 5400 ? `Synced ${Math.round(s / 60)} min ago`
    : s < 129600 ? `Synced ${Math.round(s / 3600)} h ago` : `Synced ${new Date(iso).toLocaleDateString()}`;
}

function Account({ a, onChanged }: { a: CalendarAccount; onChanged: () => void }) {
  const { run } = useLive();
  const [asking, setAsking] = useState(false);
  const picked = a.calendars.filter((c) => c.selected).map((c) => c.remote_id);
  const save = async (selected: string[], exportOn: boolean) => {
    await run(() => api.chooseCalendars(a.id, selected, exportOn));
    onChanged();
  };
  const toggle = (id: string) => void save(picked.includes(id) ? picked.filter((x) => x !== id) : [...picked, id],
    !!a.export_enabled);
  return (
    <li aria-label={`${provider(a)} ${a.label}`} className="rounded-row bg-paper-2 p-4">
      <div className="flex flex-wrap items-start gap-3">
        <span aria-hidden className="grid h-9 w-9 shrink-0 place-items-center rounded-control bg-tint-event text-tint-event-ink">
          <CalendarDays size={20} /></span>
        <div className="min-w-0 flex-1">
          <p className="font-semibold text-ink">{provider(a)}</p>
          <p className="truncate text-sm text-muted" title={a.label}>{a.label}</p>
        </div>
        {!asking && <Button size="sm" variant="danger" onClick={() => setAsking(true)}>
          <Trash2 size={15} aria-hidden /> Remove</Button>}
      </div>

      {a.last_error
        ? <p role="status" className="mt-3 rounded-control bg-today-soft px-3 py-2 text-sm text-today">Not syncing: {a.last_error}</p>
        : <p className="mt-3 text-sm text-muted">{synced(a.last_sync_at)}</p>}

      <p className="mb-1.5 mt-3 text-xs font-semibold text-ink">Shown in Pipsphere</p>
      <div className="flex flex-wrap gap-1.5">
        {a.calendars.map((c) => {
          const on = !!c.selected;
          return (
            <button key={c.remote_id} type="button" aria-pressed={on} onClick={() => toggle(c.remote_id)}
              className={cn("inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-sm font-semibold",
                on ? "bg-tint-event text-tint-event-ink" : "bg-surface text-muted hover:text-ink")}>
              {on && <Check size={15} aria-hidden />}{c.name}</button>);
        })}
      </div>

      {a.provider === "link" ? <p className="mt-3 text-sm text-muted">Read only. Read again every 10 minutes.</p>
        : <label className="mt-3 flex items-start gap-2 text-sm text-ink">
        <Checkbox checked={!!a.export_enabled}
          onChange={(checked: boolean) => void save(picked, checked)} />
        <span>Put Pipsphere's timed tasks and reminders in a calendar named <b>Pipsphere</b> on this account</span>
      </label>}

      {asking && (
        <div role="alertdialog" aria-label={`Remove ${provider(a)} ${a.label}?`}
          className="mt-3 rounded-control border border-line-strong bg-surface p-3">
          <p className="text-sm font-semibold text-ink">Remove this {provider(a)} connection?</p>
          <p className="mt-1 text-sm text-muted">{a.provider === "link" ? <>Pipsphere stops reading it and forgets the link on this {PC}. The calendar itself is not changed.</>
            : <>Pipsphere stops reading and writing it and forgets its password on this {PC}. The Pipsphere calendar and the items
              already in it stay there; delete that calendar on your phone if you no longer want it.</>}</p>
          <div className="mt-2 flex gap-2">
            <Button size="sm" variant="danger" onClick={async () => { await run(() => api.disconnectCalendar(a.id)); onChanged(); }}>
              <Trash2 size={15} aria-hidden /> Remove</Button>
            <Button size="sm" variant="ghost" onClick={() => setAsking(false)}>Cancel</Button>
          </div>
        </div>
      )}
    </li>
  );
}

export function CalendarAccountsCard({ onConnect, reloadKey = 0 }: { onConnect: () => void; reloadKey?: number }) {
  const { run, state } = useLive();
  const [accounts, setAccounts] = useState<CalendarAccount[] | null>(null);
  const [syncing, setSyncing] = useState(false);
  const load = useCallback(() => api.calendarSync().then((s) => setAccounts(s.accounts)).catch(() => undefined), []);
  useEffect(() => { void load(); }, [load, reloadKey, state?.revision]);
  useEffect(() => {  // "Synced n min ago" and a sync that just failed stay current
    const t = window.setInterval(() => void load(), 30_000);
    return () => window.clearInterval(t);
  }, [load]);
  const syncNow = async () => {
    setSyncing(true);
    await run(() => api.syncCalendars());
    setSyncing(false);
    void load();
  };
  return (
    <Card aria-label="Calendars" className="xl:col-span-2">
      <CardTitle aside={accounts?.length ? <Button size="sm" disabled={syncing} onClick={() => void syncNow()}>
        <RefreshCw size={15} aria-hidden className={cn(syncing && "animate-spin")} /> Sync now</Button> : undefined}>
        Your calendars</CardTitle>
      <p className="text-sm text-muted">Your events, next to your tasks on Today, Upcoming and Calendar. Google and Outlook connect with one private link (read only);
        iCloud can also show your Pipsphere tasks on your phone. Pipsphere syncs while it is open.</p>
      {accounts === null ? null : accounts.length === 0 ? (
        <p className="mt-4 rounded-row bg-paper-2 px-4 py-3 text-sm text-muted">No calendars connected yet.</p>
      ) : (
        <ul className="mt-4 space-y-3" aria-label="Connected calendars">
          {accounts.map((a) => <Account key={a.id} a={a} onChanged={() => void load()} />)}
        </ul>
      )}
      <Button variant={accounts?.length ? "outline" : "primary"} className="mt-4" onClick={onConnect}>
        {accounts?.length ? "Connect another account" : "Connect a calendar"}</Button>
    </Card>
  );
}
