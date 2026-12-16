import { AlarmClock, Bell, CalendarDays, Check, ChevronDown, ChevronRight, Cpu, Crosshair, House, Keyboard, ListTodo, MessagesSquare, Mic, Moon, NotebookPen, NotebookTabs, PanelLeftClose, PanelLeftOpen, Search, Settings, Star, Sun, Sunrise, Users, X } from "lucide-react";
import { createContext, useCallback, useEffect, useState } from "react";
import type { ReactNode } from "react";
import { NavLink, useLocation, useNavigate } from "react-router-dom";
import { api, ApiError } from "../api/client";
import { useLive, usePip } from "../api/live";
import { deleteChat, openChat, useChats } from "../lib/chats";
import { useTheme } from "../lib/theme";
import { usePlanJob } from "../lib/planning";
import { cn } from "../lib/utils";
import { AskPipPanel } from "./AskPipDock";
import { IconButton } from "./ui/controls";
import { ToastRegion, TopBarSlot } from "./ui/shell";
import { ErrorReportDialog } from "./ErrorReport";
import { openErrorReport } from "../api/updates";
import { PipMark } from "./PipMark";
import { PlanningNotice } from "./PlanningNotice";
import { SearchPalette, useSearchHotkey } from "./SearchPalette";
import { Button } from "./ui/button";
import { formatTime } from "../lib/format";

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

/** Favourites and recent chats/pages, deduplicated, in a section folded by default; only on the expanded rail
 *  (DESIGN v3 §5.1). Search (Ctrl+K) shows the same list before you type. */
function NoteRail() {
  const loc = useLocation();
  const nav = useNavigate();
  const { threads, openId } = useChats();
  const { state } = useLive();
  const [open, setOpen] = useState(() => localStorage.getItem("pip-rail-recent") === "1");
  const [notes, setNotes] = useState<{ id: string; title: string; starred?: number; folder?: string | null }[]>([]);
  const rev = state?.revision;
  useEffect(() => {
    let alive = true;
    api.notes().then((r) => { if (alive) setNotes(r.notes.slice(0, 8)); }).catch((e: unknown) => {
      if (!(e instanceof ApiError)) return;
    });
    return () => { alive = false; };
  }, [loc.pathname, rev]);
  const fav = notes.filter((n) => n.starred);
  const seen = new Set<string>();
  const chats = threads.filter((t) => { const k = t.title.trim().toLowerCase(); if (seen.has(k)) return false; seen.add(k); return true; }).slice(0, 5);
  const recent = notes.filter((n) => !n.starred && !seen.has(n.title.trim().toLowerCase())).slice(0, 4);
  const row = "flex h-7 min-w-0 items-center gap-1.5 rounded-control px-2 text-xs text-side-ink-2 hover:bg-side-hover hover:text-side-ink";
  if (!fav.length && !chats.length && !recent.length) return null;
  return (
    <div className="mt-2 flex min-h-0 flex-1 flex-col border-t border-side-line pt-2">
      <button type="button" aria-expanded={open} onClick={() => { setOpen(!open); localStorage.setItem("pip-rail-recent", open ? "0" : "1"); }}
        className="flex h-7 cursor-pointer items-center gap-1 px-2 text-side-muted hover:text-side-ink">
        {open ? <ChevronDown size={14} aria-hidden /> : <ChevronRight size={14} aria-hidden />}
        <span className="panel-title !text-side-muted">Pinned and recent</span></button>
      {open && <div className="min-h-0 flex-1 overflow-y-auto scroll-soft">
        {fav.map((n) => (
          <NavLink key={n.id} to={`/notes/${n.id}`} title={n.title} className={row}>
            <Star size={14} aria-hidden className="shrink-0 text-side-muted" /><span className="truncate">{n.title}</span></NavLink>))}
        {chats.map((t) => (
          <div key={t.id} className="group/row flex items-center">
            <button type="button" title={t.kind === "meeting" ? `Meetings · ${t.title}` : t.title}
              onClick={() => { openChat(t.id); nav(t.kind === "meeting" ? `/meetings/ask/${encodeURIComponent(t.id)}` : `/chat/${encodeURIComponent(t.id)}`); }}
              className={cn(row, "flex-1 cursor-pointer text-left", openId === t.id && "bg-side-active font-semibold text-side-ink")}>
              {t.kind === "meeting" ? <Users size={14} aria-hidden className="shrink-0 text-side-muted" />
                : t.kind === "day" ? <Sun size={14} aria-hidden className="shrink-0 text-side-muted" />
                : <MessagesSquare size={14} aria-hidden className="shrink-0 text-side-muted" />}
              <span className="truncate">{t.title}</span></button>
            <button type="button" aria-label={`Delete ${t.title}`} title="Delete this chat"
              className="row-actions grid h-6 w-6 shrink-0 cursor-pointer place-items-center rounded-control text-side-muted hover:bg-side-hover hover:text-side-ink"
              onClick={() => void deleteChat(t.id)}><X size={14} aria-hidden /></button>
          </div>))}
        {recent.map((n) => (
          <NavLink key={n.id} to={`/notes/${n.id}`} title={n.folder ? `${n.folder} · ${n.title}` : n.title} className={row}>
            <NotebookPen size={14} aria-hidden className="shrink-0 text-side-muted" /><span className="truncate">{n.title}</span></NavLink>))}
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
    <div role="alert" className="pointer-events-auto flex w-full flex-wrap items-center justify-between gap-2 rounded-row border border-line
      bg-surface px-3 py-2 shadow-raised">
      <p className="flex items-center gap-2 text-sm font-semibold text-ink"><AlarmClock size={18} aria-hidden className="text-tint-alarm-sub" />
        {r.test ? "Test alarm" : "Alarm"} · {formatTime(r.hhmm)} — {r.title}
        {left !== null && <span className="ml-2 font-normal">(closes by itself in {left} s)</span>}</p>
      <div className="flex gap-2">
        {!r.test && <Button size="sm" variant="ghost" onClick={() => run(() => api.ackAlarm(true))}>Snooze 5 min</Button>}
        <Button size="sm" variant="secondary" onClick={() => run(() => api.ackAlarm(false))}>Dismiss</Button>
      </div>
    </div>
  );
}

function ErrorBanner() {
  const { state, run } = useLive();
  const e = state?.error;
  if (!e) return null;
  return (
    <div role="alert" className="pointer-events-auto flex w-full flex-wrap items-center justify-between gap-2 rounded-row border border-danger-line
      bg-surface px-3 py-2 shadow-raised">
      <p className="text-sm"><span className="font-semibold text-danger">{e.title}.</span> {e.text}</p>
      <div className="flex gap-1">
        <Button size="sm" variant="ghost" onClick={() => openErrorReport(`${e.title}. ${e.text}`)}>Send error report</Button>
        <Button size="sm" variant="secondary" onClick={() => run(() => api.dismissError())}>Dismiss</Button>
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
    <div role="status" className="pointer-events-auto flex max-w-[360px] items-center gap-2 rounded-row bg-ink px-3 py-2 text-paper shadow-raised">
      <Check size={18} aria-hidden className="text-ok-line" />
      <p className="truncate text-sm" title={a.text}>{a.text}</p>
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
    <div role="status" aria-label={`PIP is recording a meeting, ${hms}`}
      className="rec-card pointer-events-auto flex w-full items-center gap-3.5 rounded-panel py-3 pl-3.5 pr-3 text-paper shadow-raised">
      <span className="relative grid h-10 w-10 shrink-0 place-items-center rounded-full bg-white/10" aria-hidden>
        <span className="absolute inset-0 animate-ping rounded-full bg-[var(--live-a)] opacity-25" />
        <span className="h-3.5 w-3.5 rounded-full bg-grad-live" /></span>
      <div className="min-w-0 flex-1">
        <p className="text-[15px] font-semibold leading-tight">Recording a meeting</p>
        <p className="mt-0.5 flex items-center gap-1.5 text-xs text-white/65">On PIP · hold KEY to stop</p>
      </div>
      <span className="rec-bars flex h-6 items-end gap-[3px]" aria-hidden>{[0, 1, 2, 3, 4].map((i) => <i key={i} style={{ animationDelay: `${i * 120}ms` }} />)}</span>
      <span className="tabular font-mono text-[22px] font-semibold leading-none tracking-tight">{hms}</span>
      <NavLink to="/meetings" className="ml-1 inline-flex h-8 shrink-0 items-center rounded-control bg-white/12 px-3 text-sm font-semibold text-white hover:bg-white/20">Open</NavLink>
    </div>
  );
}

function ConfirmBanner() {
  const { state, run } = useLive();
  const p = state?.pending_confirmation;
  if (!p) return null;
  return (
    <div role="status" className="pointer-events-auto flex w-full flex-wrap items-center justify-between gap-2 rounded-row border border-line
      bg-surface px-3 py-2 shadow-raised">
      <p className="text-sm"><span className="font-semibold">Confirm time:</span> {p.question}</p>
      <div className="flex gap-1">
        <Button size="sm" variant="ghost" onClick={() => run(() => api.dismissConfirm())}>Not now, park it</Button>
        <Button size="sm" variant="secondary" onClick={() => run(() => api.confirm())}>Confirm</Button>
      </div>
    </div>
  );
}

/* The rail (DESIGN v3 §5.1): 48 px of icons with tooltips, the selected view in the one selected style with a 2 px
   indicator. Ctrl+B (or the pin) opens it to labels; the choice is remembered. */
const tile = "relative flex h-10 w-10 shrink-0 cursor-pointer items-center justify-center rounded-control transition-colors";
const tileIdle = "text-side-muted hover:bg-side-hover hover:text-side-ink";
const tileOn = "bg-side-active text-side-ink";

function ThemeTool({ wide }: { wide: boolean }) {
  const [pref, setPref] = useTheme();
  const dark = pref === "dark" || (pref === "system" && document.documentElement.dataset.theme === "dark");
  const label = dark ? "Switch to light mode" : "Switch to dark mode";
  return (
    <button type="button" aria-label={label} title={label} onClick={() => setPref(dark ? "light" : "dark")}
      className={cn(tile, tileIdle, wide && "w-full justify-start gap-3 px-2.5")}>{dark ? <Sun size={18} aria-hidden /> : <Moon size={18} aria-hidden />}
      {wide && <span className="text-sm">{dark ? "Light mode" : "Dark mode"}</span>}</button>
  );
}

/** The link as an icon with a status dot at the foot of the rail. */
function LinkTool({ wide }: { wide: boolean }) {
  const { health, conn } = useLive();
  const offline = conn === "offline" || !health;
  const linked = !offline && health.link_state === "TETHERED";
  const label = offline ? "Service offline" : linked ? `Linked · ${health.device_transport === "SIMULATOR" ? "Simulator" : "PIP device"}` : "Standalone / Disconnected";
  return (
    <NavLink to="/device" aria-label={`PIP device: ${label}`} title={label}
      className={({ isActive }) => cn(tile, isActive ? tileOn : tileIdle, wide && "w-full justify-start gap-3 px-2.5")}>
      <Cpu size={18} aria-hidden />
      <span aria-hidden className={cn("absolute left-[21px] top-[5px] h-2 w-2 rounded-full ring-1 ring-side",
        linked ? "bg-side-ok" : offline ? "bg-side-danger" : "bg-side-muted")} />
      {wide && <span className="text-sm">PIP device</span>}
      <span role="status" aria-live="polite" className="sr-only">{label}</span>
    </NavLink>
  );
}

/** Ask PIP and the side panel share this: which right-hand panel is open (DESIGN v3 §5.3). */
export const SidePanelCtx = createContext<{ ask: boolean; setAsk: (v: boolean) => void }>({ ask: false, setAsk: () => undefined });

function isTyping(t: EventTarget | null): boolean {
  const el = t as HTMLElement | null;
  return !!el && (el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName));
}

export function AppShell({ children }: { children: ReactNode }) {
  const { error } = useLive();
  const pip = usePip();
  const loc = useLocation();
  const nav = navFor(pip.known);
  const [help, setHelp] = useState(false);
  const [search, setSearch] = useState(false);
  const [wide, setWide] = useState(() => localStorage.getItem("pip-rail") === "open");
  const [ask, setAskRaw] = useState(false);
  const [left, setLeft] = useState<HTMLElement | null>(null);
  const [right, setRight] = useState<HTMLElement | null>(null);
  const setAsk = useCallback((v: boolean) => { setAskRaw(v); if (!v) openChat(null); }, []);
  const openSearch = useCallback(() => setSearch(true), []);
  useSearchHotkey(openSearch);
  const pin = useCallback(() => setWide((w) => { localStorage.setItem("pip-rail", w ? "closed" : "open"); return !w; }), []);
  const chatPage = loc.pathname.startsWith("/chat/") || loc.pathname.startsWith("/meetings/ask");
  /* Rows (DESIGN v3 §7): j / k move between the view's list rows, Delete or Backspace presses the focused row's own
     delete action (never while typing; the item goes at once with Undo). A view with its own row keys handles them
     first (Upcoming). */
  const rowKey = (e: KeyboardEvent) => {
    const here = (document.activeElement as HTMLElement | null)?.closest<HTMLElement>("[data-listrow]") ?? null;
    if (e.key === "j" || e.key === "k") {
      const rows = [...document.querySelectorAll<HTMLElement>("main [data-listrow]")].filter((r) => r.offsetParent !== null);
      if (!rows.length) return;
      const at = here ? rows.indexOf(here) : -1;
      const next = rows[Math.max(0, Math.min(rows.length - 1, at < 0 ? 0 : at + (e.key === "j" ? 1 : -1)))];
      e.preventDefault();
      next.focus();
      next.scrollIntoView({ block: "nearest" });
    } else if ((e.key === "Delete" || e.key === "Backspace") && here) {
      const del = here.querySelector<HTMLButtonElement>('button[aria-label^="Delete "], button[aria-label^="Let go of "]');
      if (del) { e.preventDefault(); del.click(); }
    }
  };
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === "b" && !isTyping(e.target)) { e.preventDefault(); pin(); }
      else if ((e.ctrlKey || e.metaKey) && e.key === "\\") { e.preventDefault(); setAsk(!ask); }
      // "/" opens Ask PIP; a page with its own "/" search (Upcoming) handles the key first and marks it
      else if (e.key === "/" && !e.defaultPrevented && !isTyping(e.target) && !e.ctrlKey && !e.metaKey && !e.altKey && !chatPage) { e.preventDefault(); setAsk(true); }
      else if (!e.defaultPrevented && !isTyping(e.target) && !e.ctrlKey && !e.metaKey && !e.altKey) rowKey(e);
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [pin, ask, setAsk, chatPage]);
  useEffect(() => { // G5 borders stop while the window is not focused (DESIGN v3 §4.7)
    const blur = () => document.documentElement.classList.add("window-blur");
    const focus = () => document.documentElement.classList.remove("window-blur");
    window.addEventListener("blur", blur); window.addEventListener("focus", focus);
    return () => { window.removeEventListener("blur", blur); window.removeEventListener("focus", focus); };
  }, []);
  const keyOf = (to: string) => nav.findIndex((n) => n.to === to) + 1;
  const label = (to: string, l: string) => (keyOf(to) <= 9 ? `${l} (Ctrl+${keyOf(to)})` : l);
  return (
    <SidePanelCtx.Provider value={{ ask, setAsk }}>
    <TopBarSlot.Provider value={{ left, right }}>
    <div className="flex h-screen min-h-0 overflow-hidden">
      <aside aria-label="Sidebar" className={cn("z-30 flex h-screen shrink-0 flex-col border-r border-side-line bg-side py-2 text-side-ink-2 transition-[width] duration-150 ease-out",
        wide ? "w-[232px] px-2.5" : "w-16 items-center px-2")}>
        <div className={cn("mb-3 flex h-10 items-center", wide ? "justify-between px-1" : "justify-center")}>
          <span className="flex items-center gap-2" title="PIP">
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-side-ink">
              <PipMark size={28} ink="var(--color-side)" face="var(--color-side-ink)" /></span>
            {wide && <span className="text-lg font-extrabold tracking-tight text-side-ink">PIP</span>}</span>
          {wide && <button type="button" onClick={pin} aria-label="Collapse the sidebar" title="Collapse the sidebar (Ctrl+B)"
            className={cn(tile, tileIdle)}><PanelLeftClose size={18} aria-hidden /></button>}
        </div>
        <SearchPalette open={search} onOpenChange={setSearch} />
        <nav aria-label="Main" className={cn("flex flex-col gap-0.5", wide ? "" : "items-center")}>
          {nav.filter((n) => !("tool" in n)).map((n) => (
            <NavLink key={n.to} to={n.to} end={n.to === "/"} aria-label={label(n.to, n.label)}
              aria-keyshortcuts={keyOf(n.to) <= 9 ? `Control+${keyOf(n.to)}` : undefined} title={label(n.to, n.label)}
              className={({ isActive }) => cn(tile, isActive ? tileOn : tileIdle, wide && "w-full justify-start gap-3 px-2.5")}>
              {({ isActive }) => <>
                {isActive && <span aria-hidden className={cn("absolute top-1.5 bottom-1.5 w-0.5 rounded-full bg-side-ink", wide ? "-left-2" : "-left-2")} />}
                <n.icon size={20} aria-hidden />{wide && <span className={cn("truncate text-[15px]", isActive ? "font-semibold" : "font-medium")}>{n.label}</span>}
              </>}
            </NavLink>
          ))}
        </nav>
        {wide ? <NoteRail /> : <div className="flex-1" aria-hidden />}
        <nav aria-label="Tools" className={cn("relative mt-2 flex flex-col gap-0.5 border-t border-side-line pt-2", wide ? "" : "items-center")}>
          {!wide && <button type="button" onClick={pin} aria-label="Expand the sidebar" title="Expand the sidebar (Ctrl+B)"
            className={cn(tile, tileIdle)}><PanelLeftOpen size={18} aria-hidden /></button>}
          {pip.known && <LinkTool wide={wide} />}
          {nav.filter((n) => "tool" in n && !("pip" in n)).map((n) => (
            <NavLink key={n.to} to={n.to} aria-label={n.label} title={n.label}
              className={({ isActive }) => cn(tile, isActive ? tileOn : tileIdle, wide && "w-full justify-start gap-3 px-2.5")}>
              <n.icon size={20} aria-hidden />{wide && <span className="text-sm">{n.label}</span>}
            </NavLink>
          ))}
          <ThemeTool wide={wide} />
          <button type="button" onClick={() => setHelp((h) => !h)} aria-expanded={help} aria-label="Keyboard shortcuts"
            title="Keyboard shortcuts" className={cn(tile, help ? tileOn : tileIdle, wide && "w-full justify-start gap-3 px-2.5")}>
            <Keyboard size={18} aria-hidden />{wide && <span className="text-sm">Shortcuts</span>}</button>
          {help && <div role="dialog" aria-label="Keyboard shortcuts" className="absolute bottom-0 left-full z-40 ml-2 w-72 space-y-1 rounded-row border border-line bg-surface p-3 text-xs text-ink shadow-raised">
            <p className="panel-title mb-1">Shortcuts</p>
            <p><kbd>Ctrl</kbd>+<kbd>K</kbd> search · <kbd>/</kbd> Ask PIP · <kbd>Ctrl</kbd>+<kbd>{"\\"}</kbd> side panel</p>
            <p><kbd>Ctrl</kbd>+<kbd>1</kbd>–<kbd>9</kbd> views · <kbd>Ctrl</kbd>+<kbd>B</kbd> sidebar · <kbd>Ctrl</kbd>+<kbd>Tab</kbd> tabs</p>
            <p><kbd>Ctrl</kbd>+<kbd>Z</kbd> undo a delete · <kbd>Esc</kbd> one level back</p>
            <p><kbd>Space</kbd> start / pause the timer · <kbd>N</kbd> brain dump · <kbd>S</kbd> split the step</p>
            <p className="text-muted">In a meeting: <kbd>Space</kbd> play · <kbd>J</kbd>/<kbd>L</kbd> ±5 s · <kbd>/</kbd> search · <kbd>N</kbd> next match</p>
          </div>}
        </nav>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-[52px] shrink-0 items-center gap-3 border-b border-line bg-paper/85 pl-5 pr-3 backdrop-blur-xl">
          <div ref={setLeft} className="flex h-full min-w-0 flex-1 items-center" />
          <div ref={setRight} className="flex shrink-0 items-center" />
          <div className="flex shrink-0 items-center gap-1 border-l border-line pl-2">
            <IconButton label="Open search" shortcut="Ctrl+K" onClick={openSearch}><Search size={18} aria-hidden /></IconButton>
            {!chatPage && <button type="button" onClick={() => setAsk(!ask)} aria-pressed={ask} aria-keyshortcuts="/" title="Ask PIP (/)"
              className={cn("flex h-9 cursor-pointer items-center gap-2 rounded-control px-3 text-sm font-semibold transition-colors",
                ask ? "bg-accent-soft text-ink" : "text-ink-2 hover:bg-paper-2 hover:text-ink")}>
              <PipMark size={20} ink="currentColor" face="var(--color-paper)" />Ask PIP</button>}
          </div>
        </header>
        <div className="flex min-h-0 flex-1">
          <main className="scroll-soft min-w-0 flex-1 overflow-y-auto px-5 py-4">
            {children}
          </main>
          {ask && !chatPage && <AskPipPanel onClose={() => setAsk(false)} />}
        </div>
        <ErrorReportDialog />
        <div className={cn("pointer-events-none fixed bottom-4 z-[60] flex w-[min(400px,calc(100vw-2rem))] flex-col items-end gap-2",
          ask && !chatPage ? "right-[392px]" : "right-4")}>
          <AlarmBanner />
          <PlanningNotice />
          <ErrorBanner />
          <ConfirmBanner />
          <RecordingBanner />
          <AckBanner />
          {error && <p role="alert" className="pointer-events-auto max-w-[360px] rounded-row bg-ink px-3 py-2 text-sm text-paper shadow-raised">
            {error} <button type="button" className="ml-1 font-semibold underline" onClick={() => openErrorReport(error)}>Send error report</button></p>}
        </div>
        <ToastRegion />
      </div>
    </div>
    </TopBarSlot.Provider>
    </SidePanelCtx.Provider>
  );
}
