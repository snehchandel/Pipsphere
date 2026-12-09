import { AlarmClock, Bell, CalendarDays, Check, Cpu, Crosshair, Folder as FolderIcon, FolderPlus, House, Keyboard, ListTodo, MessagesSquare, Mic, Moon, NotebookPen, NotebookTabs, Search, Settings, Sun, Sunrise, Users, X } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import type { ReactNode } from "react";
import { NavLink, useLocation, useNavigate } from "react-router-dom";
import { api, ApiError } from "../api/client";
import { useLive, usePip } from "../api/live";
import type { Folder } from "../api/types";
import { deleteChat, openChat, useChats } from "../lib/chats";
import { useTheme } from "../lib/theme";
import { usePlanJob } from "../lib/planning";
import { cn } from "../lib/utils";
import { AskPipDock } from "./AskPipDock";
import { ErrorReportDialog } from "./ErrorReport";
import { openErrorReport } from "../api/updates";
import { PipMark } from "./PipMark";
import { PlanningNotice } from "./PlanningNotice";
import { SearchPalette, useSearchHotkey } from "./SearchPalette";
import { StatusPill } from "./StatusPill";
import { Button } from "./ui/button";

export const NAV = [
  { to: "/", label: "Today", icon: House },
  { to: "/upcoming", label: "Upcoming", icon: Sunrise },
  { to: "/calendar", label: "Calendar", icon: CalendarDays },
  { to: "/notes", label: "Notes", icon: NotebookPen },
  { to: "/tasks", label: "Tasks", icon: ListTodo },
  { to: "/reminders", label: "Reminders", icon: Bell },
  { to: "/voice", label: "Brain Dump", icon: Mic },
  { to: "/focus", label: "Focus", icon: Crosshair },
  { to: "/review", label: "Review", icon: NotebookTabs },
  { to: "/meetings", label: "Meetings", icon: Users },
  { to: "/alarms", label: "Alarms", icon: AlarmClock },
  { to: "/device", label: "PIP device", icon: Cpu, pip: true, tool: true },
  { to: "/settings", label: "Settings", icon: Settings, tool: true },
];

/** The views (sidebar) and tools (rail), in key order: "PIP device" only once a board was connected to this app. */
export function navFor(pipKnown: boolean) {
  return NAV.filter((n) => pipKnown || !("pip" in n));
}

function NoteRail() {
  const loc = useLocation();
  const nav = useNavigate();
  const { threads, openId } = useChats();
  const { state } = useLive();
  const [notes, setNotes] = useState<{ id: string; title: string; starred?: number; folder?: string | null }[]>([]);
  const [folders, setFolders] = useState<Folder[]>([]);
  const rev = state?.revision;
  useEffect(() => {
    let alive = true;
    api.notes().then((r) => { if (alive) setNotes(r.notes.slice(0, 8)); }).catch((e: unknown) => {
      if (!(e instanceof ApiError)) return;
    });
    api.folders().then((r) => { if (alive) setFolders(r.folders); }).catch(() => undefined);
    return () => { alive = false; };
  }, [loc.pathname, rev]);
  const newFolder = async () => {
    const name = window.prompt("Name of the new folder")?.trim();
    if (!name) return;
    const f = await api.newFolder(name);
    nav(`/folders/${f.id}`);
  };
  const fav = notes.filter((n) => n.starred);
  const recent = notes.filter((n) => !n.starred).slice(0, 4);
  return (
    <div className="mt-4 hidden min-h-0 flex-1 flex-col gap-3 overflow-y-auto border-t border-side-line pt-3 lg:flex">
      <div>
        <div className="flex items-center justify-between pr-1">
          <p className="px-3 pb-1 text-xs font-semibold text-side-muted">Folders</p>
          <button type="button" aria-label="New folder" title="New folder" onClick={() => void newFolder()}
            className="grid h-6 w-6 place-items-center rounded-full text-side-muted hover:bg-side-hover hover:text-side-ink">
            <FolderPlus size={13} aria-hidden /></button>
        </div>
        {folders.length === 0 && <p className="px-3 text-xs text-side-muted">Group notes, tasks and reminders.</p>}
        {folders.map((f) => {
          const n = f.counts.notes + f.counts.tasks + f.counts.reminders;
          return (
            <NavLink key={f.id} to={`/folders/${f.id}`} title={`${f.name}: ${f.counts.tasks} open tasks, ${f.counts.notes} notes, ${f.counts.reminders} reminders`}
              className={({ isActive }) => cn("flex items-center gap-2 rounded-[10px] px-3 py-1 text-xs hover:bg-side-hover hover:text-side-ink",
                isActive ? "bg-side-active font-semibold text-side-ink" : "text-side-ink-2")}>
              <FolderIcon size={13} aria-hidden className="shrink-0 text-side-muted" />
              <span className="min-w-0 flex-1 truncate">{f.name}</span>
              {n > 0 && <span className="tabular text-xs text-side-muted">{n}</span>}
            </NavLink>);
        })}
      </div>
      {fav.length > 0 && <div>
        <p className="px-3 pb-1 text-xs font-semibold text-side-muted">Favorites</p>
        {fav.map((n) => (
          <NavLink key={n.id} to={`/notes/${n.id}`} title={n.title}
            className="block truncate rounded-[10px] px-3 py-1 text-xs text-side-ink-2 hover:bg-side-hover hover:text-side-ink">
            {n.title}</NavLink>))}
      </div>}
      {(threads.length > 0 || recent.length > 0) && <div>
        <p className="px-3 pb-1 text-xs font-semibold text-side-muted">Recent</p>
        {threads.slice(0, 8).map((t) => (
          <div key={t.id} className="flex items-center gap-0.5 pr-1">
            {/* a question about meetings opens on its own page; Ask PIP chats open on their own page, day readouts on Today */}
            <button type="button" title={t.kind === "meeting" ? `Meetings · ${t.title}` : t.title}
              onClick={() => { openChat(t.id); nav(t.kind === "meeting" ? `/meetings/ask/${encodeURIComponent(t.id)}` : t.kind === "ask" ? `/chat/${encodeURIComponent(t.id)}` : "/"); }}
              className={cn("flex min-w-0 flex-1 items-center gap-1.5 rounded-[10px] px-3 py-1 text-left text-xs hover:bg-side-hover hover:text-side-ink",
                openId === t.id ? "font-semibold text-side-today" : "text-side-ink-2")}>
              {t.kind === "meeting" && <Users size={12} aria-hidden className="shrink-0 text-side-muted" />}
              {t.kind === "ask" && <MessagesSquare size={12} aria-hidden className="shrink-0 text-side-muted" />}
              <span className="truncate">{t.title}</span></button>
            <button type="button" aria-label={`Delete ${t.title}`} title="Delete this chat"
              className="grid h-6 w-6 shrink-0 place-items-center rounded-full text-side-muted hover:bg-side-hover hover:text-side-ink"
              onClick={() => void deleteChat(t.id)}>
              <X size={13} aria-hidden /></button>
          </div>))}
        {recent.map((n) => (
          <NavLink key={n.id} to={`/notes/${n.id}`} title={n.folder ? `${n.folder} · ${n.title}` : n.title}
            className="block truncate rounded-[10px] px-3 py-1 text-xs text-side-ink-2 hover:bg-side-hover hover:text-side-ink">
            {n.folder ? <span className="text-side-muted">{n.folder} · </span> : null}{n.title}</NavLink>))}
      </div>}
    </div>
  );
}

function AlarmBanner() {
  const { state, run } = useLive();
  const [now, setNow] = useState(() => Date.now());
  const r = state?.ringing;
  useEffect(() => {
    if (!r?.test) return;
    const t = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, [r?.test]);
  if (!r) return null;
  const left = r.test && r.expires_at_ms ? Math.max(0, Math.ceil((r.expires_at_ms - now) / 1000)) : null;
  return (
    <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-xl
      bg-accent-soft px-4 py-3 shadow-raised">
      <p className="text-sm font-semibold text-accent-ink">
        {r.test ? "Test alarm" : "Alarm"} · {r.hhmm} — {r.title}
        {left !== null && <span className="ml-2 font-normal">(closes by itself in {left} s)</span>}</p>
      <div className="flex gap-2">
        {!r.test && <Button size="sm" onClick={() => run(() => api.ackAlarm(true))}>Snooze 5 min</Button>}
        <Button size="sm" variant="primary" onClick={() => run(() => api.ackAlarm(false))}>Dismiss</Button>
      </div>
    </div>
  );
}

function ErrorBanner() {
  const { state, run } = useLive();
  const e = state?.error;
  if (!e) return null;
  return (
    <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-xl
      bg-danger-soft px-4 py-3 shadow-raised">
      <p className="text-sm"><span className="font-semibold text-danger">{e.title}.</span> {e.text}</p>
      <div className="flex gap-2">
        <Button size="sm" onClick={() => openErrorReport(`${e.title}. ${e.text}`)}>Send error report</Button>
        <Button size="sm" variant="primary" onClick={() => run(() => api.dismissError())}>Dismiss</Button>
      </div>
    </div>
  );
}

function AckBanner() {
  // "Alarm set: Wed 05:00" - shown for a few seconds after PIP schedules something
  const { state } = useLive();
  const plan = usePlanJob();
  const a = state?.ack;
  const [hidden, setHidden] = useState<number | null>(null);
  useEffect(() => {
    if (!a) return;
    const t = window.setTimeout(() => setHidden(a.id), 8000);
    return () => window.clearTimeout(t);
  }, [a]);
  // a plan's outcome card already says what was added ("Added to today: ..." would repeat it)
  if (!a || hidden === a.id || plan) return null;
  return (
    <div role="status" className="flex items-center gap-2 rounded-xl bg-ok-soft px-4 py-3 shadow-raised">
      <Check size={16} aria-hidden className="text-ok" />
      <p className="text-sm font-semibold text-ok">{a.text}</p>
    </div>
  );
}

function RecordingBanner() {
  // PIP is recording a meeting: show it everywhere, with the running time (from the meetings status)
  const { meetingEvt } = useLive();
  const [rec, setRec] = useState<{ id: string; recorded_s: number; at: number } | null>(null);
  const [s, setS] = useState(0);
  useEffect(() => {
    let alive = true;
    const load = () => api.meetings().then((m) => {
      if (!alive) return;
      const r = m.status.recording[0];
      setRec(r ? { ...r, at: Date.now() } : null);
      if (r) setS(Math.floor(r.recorded_s));
    }).catch(() => undefined);
    void load();
    const t = window.setInterval(load, 15000);
    return () => { alive = false; window.clearInterval(t); };
  }, [meetingEvt.n]);
  useEffect(() => {
    if (!rec) return;
    const t = window.setInterval(() => setS(Math.floor(rec.recorded_s + (Date.now() - rec.at) / 1000)), 1000);
    return () => window.clearInterval(t);
  }, [rec]);
  if (!rec) return null;
  const hms = `${s >= 3600 ? `${Math.floor(s / 3600)}:` : ""}${String(Math.floor(s / 60) % 60).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
  return (
    <div role="status" className="flex flex-wrap items-center justify-between gap-3 rounded-xl
      bg-danger-soft px-4 py-3 shadow-raised">
      <p className="flex items-center gap-2 text-sm font-semibold text-danger">
        <span className="h-2.5 w-2.5 animate-pulse rounded-full bg-danger" aria-hidden />
        PIP is recording a meeting · <span className="tabular">{hms}</span>
        <span className="font-normal text-ink-2">— hold KEY on PIP to stop; the transcript appears in Meetings.</span></p>
      <NavLink to="/meetings" className="text-sm font-semibold underline">Open Meetings</NavLink>
    </div>
  );
}

function ConfirmBanner() {
  const { state, run } = useLive();
  const p = state?.pending_confirmation;
  if (!p) return null;
  return (
    <div role="status" className="flex flex-wrap items-center justify-between gap-3 rounded-xl
      bg-surface px-4 py-3 shadow-raised">
      <p className="text-sm"><span className="font-semibold">Confirm time:</span> {p.question}</p>
      <div className="flex gap-2">
        <Button size="sm" onClick={() => run(() => api.dismissConfirm())}>Not now — park it</Button>
        <Button size="sm" variant="primary" onClick={() => run(() => api.confirm())}>Confirm</Button>
      </div>
    </div>
  );
}

/** Tool button at the foot of the sidebar (BRAND.md §5): quiet icon, the current page tinted like a nav item. */
const tile = "flex h-9 w-9 shrink-0 items-center justify-center rounded-[10px]";
const tileIdle = "text-side-muted hover:bg-side-hover hover:text-side-ink";
const tileOn = "bg-side-active text-side-today";

function ThemeTool() {
  const [pref, setPref] = useTheme();
  const dark = pref === "dark" || (pref === "system" && document.documentElement.dataset.theme === "dark");
  const label = dark ? "Switch to light mode" : "Switch to dark mode";
  return (
    <button type="button" aria-label={label} title={label} onClick={() => setPref(dark ? "light" : "dark")}
      className={cn(tile, tileIdle)}>{dark ? <Sun size={18} aria-hidden /> : <Moon size={18} aria-hidden />}</button>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const { error } = useLive();
  const pip = usePip();
  const nav = navFor(pip.known);
  const [help, setHelp] = useState(false);
  const [search, setSearch] = useState(false);
  const openSearch = useCallback(() => setSearch(true), []);
  useSearchHotkey(openSearch);
  // number keys follow the order of navFor(): views first, then the tools
  const keyOf = (to: string) => nav.findIndex((n) => n.to === to) + 1;
  return (
    <div className="flex min-h-full">
      {/* The coloured sidebar: where you are (BRAND.md §5) */}
      <aside aria-label="Sidebar" className="sticky top-0 z-30 flex h-screen w-[68px] shrink-0 flex-col border-r border-side-line bg-side px-2 py-4
        text-side-ink-2 lg:w-[212px] lg:px-3">
        <div className="mb-6 flex items-center gap-2.5 px-1.5">
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-side-ink">
            <PipMark size={26} ink="var(--color-side)" face="var(--color-side-ink)" /></span>
          <div className="hidden leading-tight lg:block">
            <p className="text-lg font-extrabold text-side-ink">PIP</p>
            <p className="text-xs text-side-muted">Plan, focus, achieve</p>
          </div>
        </div>
        {/* search everything (Ctrl+K): each hit opens in its home tab */}
        <button type="button" onClick={openSearch} aria-label="Open search" title="Search (Ctrl+K)" aria-keyshortcuts="Control+K"
          className="mb-3 flex items-center justify-center gap-3 rounded-[10px] bg-side-hover px-2 py-2 text-sm font-medium text-side-muted
            hover:text-side-ink lg:justify-start lg:px-3">
          <Search size={18} aria-hidden /> <span className="hidden flex-1 text-left lg:inline">Search</span>
          <kbd className="hidden text-xs font-semibold lg:inline">Ctrl K</kbd></button>
        <SearchPalette open={search} onOpenChange={setSearch} />
        <nav aria-label="Main" className="flex flex-col gap-0.5">
          {nav.filter((n) => !("tool" in n)).map((n) => (
            <NavLink key={n.to} to={n.to} end={n.to === "/"} aria-keyshortcuts={keyOf(n.to) <= 9 ? String(keyOf(n.to)) : undefined}
              title={keyOf(n.to) <= 9 ? `${n.label} (${keyOf(n.to)})` : n.label}
              className={({ isActive }) => cn("flex items-center justify-center gap-3 rounded-[10px] px-2 py-2 text-sm lg:justify-start lg:px-3",
                isActive ? "bg-side-active font-semibold text-side-today"
                  : "font-medium text-side-ink-2 hover:bg-side-hover hover:text-side-ink")}>
              <n.icon size={18} aria-hidden /> <span className="hidden lg:inline">{n.label}</span>
            </NavLink>
          ))}
        </nav>
        <NoteRail />
        <div className="flex-1 lg:hidden" aria-hidden />
        {/* Link status right under the menu (BRAND.md §5) */}
        {pip.known && <div className="mt-4 border-t border-side-line pt-3"><StatusPill /></div>}
        {/* Tools at the foot of the sidebar: the device, settings, light/dark and the shortcuts (BRAND.md §5) */}
        <nav aria-label="Tools" className="relative mt-3 flex flex-col items-center gap-1 border-t border-side-line pt-3
          lg:flex-row lg:justify-between lg:px-1">
          {nav.filter((n) => "tool" in n).map((n) => (
            <NavLink key={n.to} to={n.to} aria-label={n.label} title={n.label}
              className={({ isActive }) => cn(tile, isActive ? tileOn : tileIdle)}>
              <n.icon size={18} aria-hidden />
            </NavLink>
          ))}
          <ThemeTool />
          <button type="button" onClick={() => setHelp((h) => !h)} aria-expanded={help} aria-label="Keyboard shortcuts"
            title="Keyboard shortcuts" className={cn(tile, help ? tileOn : tileIdle)}>
            <Keyboard size={18} aria-hidden /></button>
          {help && <div role="dialog" aria-label="Keyboard shortcuts" className="absolute bottom-12 left-0 z-40 w-64 rounded-xl bg-surface p-3 text-xs text-ink shadow-raised">
            <p><kbd>Space</kbd> start / pause the timer</p><p><kbd>N</kbd> brain dump · <kbd>S</kbd> split the step</p>
            <p><kbd>1</kbd>–<kbd>9</kbd> switch the first views</p>
            <p className="mt-1 text-muted">In a meeting: <kbd>Space</kbd> play · <kbd>J</kbd>/<kbd>L</kbd> ±5 s · <kbd>/</kbd> search · <kbd>N</kbd> next match</p>
          </div>}
        </nav>
      </aside>
      <main className="w-full min-w-0 flex-1 px-4 py-6 sm:px-6">
        <div className="pointer-events-none fixed top-4 z-40 flex w-max max-w-[min(40rem,calc(100%-6rem))] flex-col gap-2
          left-[5.25rem] lg:left-[14.5rem]">
          <div className="pointer-events-auto flex w-max max-w-full flex-col gap-2">
            <AlarmBanner />
            <PlanningNotice />
            <ErrorBanner />
            <AckBanner />
            <ConfirmBanner />
            <RecordingBanner />
            {error && <p role="alert" className="rounded-xl bg-surface px-4 py-2 text-sm text-ink-2 shadow-raised">
              {error} <button type="button" className="ml-1 font-semibold underline" onClick={() => openErrorReport(error)}>Send error report</button></p>}
          </div>
        </div>
        {children}
        <ErrorReportDialog />
        <AskPipDock />
      </main>
    </div>
  );
}
