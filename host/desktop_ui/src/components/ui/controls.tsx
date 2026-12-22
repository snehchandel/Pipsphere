import { Check, ChevronDown, ChevronLeft, ChevronRight, Clock3, Search } from "lucide-react";
import { Children, isValidElement, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { ButtonHTMLAttributes, ChangeEvent, KeyboardEvent as RKeyboardEvent, ReactElement, ReactNode } from "react";
import { createPortal } from "react-dom";
import { formatDate, formatTime, is12h } from "../../lib/format";
import { cn } from "../../lib/utils";

/* One of each control (DESIGN v3 §6). No browser-default select, checkbox, time or date field anywhere (§3.9). */

/* ---------------------------------------------------------------- Checkbox */

export type CheckKind = "task" | "reminder" | "alarm" | "event" | "meeting" | "plain";

const KIND_BOX: Record<CheckKind, { off: string; on: string; round: boolean; word: string }> = {
  task: { off: "border-kind-task bg-tint-task/45", on: "border-kind-task bg-kind-task text-surface", round: false, word: "Task" },
  reminder: { off: "border-kind-reminder bg-tint-reminder/45", on: "border-kind-reminder bg-kind-reminder text-surface", round: true, word: "Reminder" },
  alarm: { off: "border-kind-alarm bg-tint-alarm/45", on: "border-kind-alarm bg-kind-alarm text-surface", round: true, word: "Alarm" },
  event: { off: "border-kind-event bg-tint-event/45", on: "border-kind-event bg-kind-event text-surface", round: false, word: "Event" },
  meeting: { off: "border-kind-meeting bg-kind-meeting-soft", on: "border-kind-meeting bg-kind-meeting text-surface", round: false, word: "Meeting item" },
  plain: { off: "border-line-strong", on: "border-ok bg-ok text-surface", round: false, word: "" },
};

/** The kind-coloured box (task: square, reminder: circle) that says what an item is and ticks it off. The kind word
 *  is its tooltip, never a pill on the row. `important` draws the box in the signal red. */
export function KindCheck({ kind, checked, onChange, label, important, disabled, className, size = 16 }: {
  kind: CheckKind; checked: boolean; onChange?: (next: boolean) => void; label: string; important?: boolean;
  disabled?: boolean; className?: string; size?: number;
}) {
  const k = KIND_BOX[kind];
  return (
    <button type="button" role="checkbox" aria-checked={checked} aria-label={label} disabled={disabled || !onChange}
      title={k.word ? `${k.word}${important ? " · important" : ""}` : undefined}
      onClick={(e) => { e.stopPropagation(); onChange?.(!checked); }} onPointerDown={(e) => e.stopPropagation()}
      style={{ width: size, height: size }}
      className={cn("grid shrink-0 cursor-pointer place-items-center border-[1.5px] transition-colors disabled:cursor-default",
        k.round ? "rounded-full" : "rounded-inner", checked ? (important ? "border-today bg-today text-surface" : k.on)
          : important ? "border-today hover:bg-today-soft" : cn(k.off, "hover:bg-paper-2"), className)}>
      {checked && <Check size={size - 5} strokeWidth={3} aria-hidden />}
    </button>
  );
}

/** A plain checkbox with its label (settings, options). Keyboard: Space toggles. */
export function Checkbox({ checked, onChange, label, children, disabled, id, className, hint }: {
  checked: boolean; onChange: (next: boolean) => void; label?: string; children?: ReactNode; disabled?: boolean;
  id?: string; className?: string; hint?: string;
}) {
  const auto = useId();
  const lid = `${id ?? auto}-l`;
  return (
    <span className={cn("inline-flex items-center gap-2 text-sm text-ink-2", disabled && "opacity-50", className)} title={hint}>
      <button type="button" role="checkbox" id={id} aria-checked={checked} disabled={disabled}
        aria-label={children ? undefined : label} aria-labelledby={children ? lid : undefined}
        onClick={() => onChange(!checked)}
        className={cn("grid h-4 w-4 shrink-0 cursor-pointer place-items-center rounded-inner border-[1.5px] transition-colors",
          checked ? "border-accent bg-accent text-on-accent" : "border-line-strong bg-surface hover:border-muted")}>
        {checked && <Check size={13} strokeWidth={3} aria-hidden />}
      </button>
      {children && <span id={lid} className="cursor-pointer select-none" onClick={() => !disabled && onChange(!checked)}>{children}</span>}
    </span>
  );
}

/* ---------------------------------------------------------------- Tabs and segmented */

export interface TabDef<T extends string> { value: T; label: ReactNode; count?: number; icon?: ReactNode; title?: string }

/** Tabs: full-contrast text with a 2 px indicator that glides between them, muted counts (DESIGN v3 §5.2).
 *  Ctrl+Tab / Ctrl+Shift+Tab move through them when `hotkeys` is on (one tab set per view). */
export function Tabs<T extends string>({ tabs, value, onChange, label, className, hotkeys }: {
  tabs: TabDef<T>[]; value: T; onChange: (v: T) => void; label: string; className?: string; hotkeys?: boolean;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [ind, setInd] = useState<{ x: number; w: number } | null>(null);
  useLayoutEffect(() => {
    const el = box.current?.querySelector<HTMLElement>('[aria-selected="true"]');
    if (el) setInd({ x: el.offsetLeft, w: el.offsetWidth });
  }, [value, tabs.length]);
  useEffect(() => {
    if (!hotkeys) return;
    const key = (e: KeyboardEvent) => {
      if (!e.ctrlKey || e.key !== "Tab") return;
      e.preventDefault();
      const i = tabs.findIndex((t) => t.value === value);
      const n = tabs[(i + (e.shiftKey ? -1 : 1) + tabs.length) % tabs.length];
      if (n) onChange(n.value);
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [hotkeys, tabs, value, onChange]);
  const move = (e: RKeyboardEvent, i: number) => {
    const d = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!d) return;
    e.preventDefault();
    const n = tabs[(i + d + tabs.length) % tabs.length];
    onChange(n.value);
    (box.current?.querySelectorAll<HTMLElement>('[role="tab"]')[(i + d + tabs.length) % tabs.length])?.focus();
  };
  return (
    <div ref={box} role="tablist" aria-label={label} className={cn("relative flex h-full items-stretch gap-1", className)}>
      {tabs.map((t, i) => {
        const on = t.value === value;
        return (
          <button key={t.value} type="button" role="tab" aria-selected={on} tabIndex={on ? 0 : -1} title={t.title}
            onClick={() => onChange(t.value)} onKeyDown={(e) => move(e, i)}
            className={cn("flex cursor-pointer items-center gap-1.5 whitespace-nowrap px-2 text-sm font-medium transition-colors",
              on ? "text-ink" : "text-ink-2 hover:text-ink")}>
            {t.icon}{t.label}
            {t.count !== undefined && <span className="tabular font-mono text-xs text-muted">{t.count}</span>}
          </button>
        );
      })}
      {ind && <span aria-hidden className="tab-ind pointer-events-none absolute bottom-0 left-0 h-0.5 rounded-full bg-accent"
        style={{ width: ind.w, transform: `translateX(${ind.x}px)` }} />}
    </div>
  );
}

/** A small in-panel choice (6 px outer, 4 px selected segment, 28 px tall). Not for view tabs. */
export function Segmented<T extends string>({ options, value, onChange, label, className }: {
  options: { value: T; label: ReactNode; title?: string; icon?: ReactNode }[]; value: T; onChange: (v: T) => void;
  label: string; className?: string;
}) {
  return (
    <div role="radiogroup" aria-label={label} className={cn("inline-flex h-7 items-stretch gap-0.5 rounded-control bg-paper-2 p-0.5", className)}>
      {options.map((o) => (
        <button key={o.value} type="button" role="radio" aria-checked={o.value === value} title={o.title}
          onClick={() => onChange(o.value)}
          className={cn("flex cursor-pointer items-center gap-1 rounded-inner px-2.5 text-xs font-semibold transition-colors",
            o.value === value ? "bg-surface text-ink shadow-[0_0_0_1px_var(--color-line)]" : "text-ink-2 hover:text-ink")}>
          {o.icon}{o.label}</button>))}
    </div>
  );
}

/* ---------------------------------------------------------------- IconButton */

/** A 28 px ghost icon button with a tooltip that names it (and its shortcut). */
export function IconButton({ label, shortcut, className, children, active, ...p }: ButtonHTMLAttributes<HTMLButtonElement> & {
  label: string; shortcut?: string; active?: boolean;
}) {
  return (
    <button type="button" aria-label={label} title={shortcut ? `${label} (${shortcut})` : label}
      aria-keyshortcuts={shortcut?.replaceAll("Ctrl", "Control").replaceAll("⌘", "Meta")}
      className={cn("grid h-7 w-7 shrink-0 cursor-pointer place-items-center rounded-control text-ink-2 transition-colors hover:bg-paper-2 hover:text-ink disabled:cursor-default disabled:opacity-40",
        active && "bg-accent-soft text-ink", className)} {...p}>{children}</button>
  );
}

/* ---------------------------------------------------------------- Popover */

/** A floating layer under (or over) an anchor, in a portal so a panel's overflow never clips it. Opened from a dialog it
 *  still takes clicks and typing: a modal dialog switches both off for everything outside itself. */
export function Popover({ anchor, open, onClose, children, className, align = "start", width }: {
  anchor: HTMLElement | null; open: boolean; onClose: () => void; children: ReactNode; className?: string;
  align?: "start" | "end"; width?: number | "anchor";
}) {
  const box = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<{ top: number; left: number; w: number; up: boolean } | null>(null);
  useLayoutEffect(() => {
    if (!open || !anchor) return;
    const place = () => {
      const r = anchor.getBoundingClientRect();
      const h = box.current?.offsetHeight ?? 280;
      const up = r.bottom + h + 8 > window.innerHeight && r.top > h + 8;
      const w = width === "anchor" ? r.width : (width ?? box.current?.offsetWidth ?? 220);
      let left = align === "end" ? r.right - w : r.left;
      left = Math.max(8, Math.min(left, window.innerWidth - w - 8));
      setPos({ top: up ? r.top - h - 4 : r.bottom + 4, left, w, up });
    };
    place();
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => { window.removeEventListener("resize", place); window.removeEventListener("scroll", place, true); };
  }, [open, anchor, align, width]);
  useEffect(() => {
    if (!open) return;
    const off = (e: MouseEvent) => {
      const t = e.target as Node;
      if (!box.current?.contains(t) && !anchor?.contains(t)) onClose();
    };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); anchor?.focus(); } };
    document.addEventListener("mousedown", off);
    document.addEventListener("keydown", esc, true);
    // the dialog's focus trap listens on document: don't let it see the focus move in here (React listens further in)
    const page = document.documentElement;
    const keep = (e: FocusEvent) => { if (box.current?.contains((e.type === "focusout" ? e.relatedTarget : e.target) as Node | null)) e.stopPropagation(); };
    page.addEventListener("focusin", keep);
    page.addEventListener("focusout", keep);
    return () => {
      document.removeEventListener("mousedown", off);
      document.removeEventListener("keydown", esc, true);
      page.removeEventListener("focusin", keep);
      page.removeEventListener("focusout", keep);
    };
  }, [open, anchor, onClose]);
  if (!open) return null;
  return createPortal(
    <div ref={box} className={cn("pointer-events-auto fixed z-[70] rounded-row border border-line bg-surface p-1 text-ink shadow-raised", className)}
      style={{ top: pos?.top ?? -9999, left: pos?.left ?? -9999, width: width === "anchor" ? pos?.w : width }}>
      {children}
    </div>, document.body);
}

/* ---------------------------------------------------------------- Select */

interface Opt { value: string; label: string; disabled?: boolean; group?: string }

function optionsOf(children: ReactNode, group?: string): Opt[] {
  const out: Opt[] = [];
  Children.forEach(children, (c) => {
    if (!isValidElement(c)) return;
    const el = c as ReactElement<{ value?: string | number; children?: ReactNode; disabled?: boolean; label?: string }>;
    if (el.type === "optgroup") out.push(...optionsOf(el.props.children, el.props.label));
    else if (el.type === "option") {
      const text = Children.toArray(el.props.children).join("");
      out.push({ value: String(el.props.value ?? text), label: text, disabled: el.props.disabled, group });
    }
  });
  return out;
}

export interface SelectProps {
  value?: string | number; defaultValue?: string; onChange?: (e: ChangeEvent<HTMLSelectElement>) => void;
  onValueChange?: (v: string) => void; children: ReactNode; id?: string; className?: string; disabled?: boolean;
  "aria-label"?: string; title?: string; name?: string; size?: "sm" | "md"; placeholder?: string;
}

/** The app's select: a button that opens a list. Takes `<option>` / `<optgroup>` children like the native one, so a
 *  native select swaps in place. Eight or more options get a search field (auto-focused); Up/Down/Enter/Esc work;
 *  groups have sticky headers; the list is at most 300 px tall. */
export function Select({ value, defaultValue, onChange, onValueChange, children, id, className, disabled, title, name,
  size = "md", placeholder, ...aria }: SelectProps) {
  const opts = useMemo(() => optionsOf(children), [children]);
  const [own, setOwn] = useState(defaultValue ?? "");
  const cur = value !== undefined ? String(value) : own;
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [hi, setHi] = useState(0);
  const [btn, setBtn] = useState<HTMLButtonElement | null>(null);
  const list = useRef<HTMLDivElement>(null);
  const shown = q ? opts.filter((o) => o.label.toLowerCase().includes(q.toLowerCase())) : opts;
  const sel = opts.find((o) => o.value === cur);
  const pick = (o: Opt) => {
    if (o.disabled) return;
    setOwn(o.value);
    onValueChange?.(o.value);
    onChange?.({ target: { value: o.value, name }, currentTarget: { value: o.value, name } } as unknown as ChangeEvent<HTMLSelectElement>);
    setOpen(false);
    setQ("");
    btn?.focus();
  };
  const openList = () => { setHi(Math.max(0, opts.findIndex((o) => o.value === cur))); setOpen(true); };
  useEffect(() => {
    list.current?.querySelector<HTMLElement>(`[data-i="${hi}"]`)?.scrollIntoView({ block: "nearest" });
  }, [hi]);
  const key = (e: RKeyboardEvent) => {
    if (e.key === "ArrowDown") { e.preventDefault(); if (!open) openList(); else setHi((h) => Math.min(shown.length - 1, h + 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setHi((h) => Math.max(0, h - 1)); }
    else if (e.key === "Enter" && open) { e.preventDefault(); if (shown[hi]) pick(shown[hi]); }
    else if (e.key === "Home" && open) { e.preventDefault(); setHi(0); }
    else if (e.key === "End" && open) { e.preventDefault(); setHi(shown.length - 1); }
  };
  return (
    <>
      <button ref={setBtn} type="button" id={id} name={name} disabled={disabled} title={title} aria-haspopup="listbox"
        aria-expanded={open} aria-label={aria["aria-label"]} onClick={() => (open ? setOpen(false) : openList())} onKeyDown={key}
        className={cn("flex w-full min-w-0 cursor-pointer items-center justify-between gap-2 rounded-control border border-line bg-surface px-2.5 text-left text-sm text-ink",
          "hover:border-line-strong focus-visible:border-accent disabled:cursor-default disabled:opacity-50",
          size === "sm" ? "h-7 text-xs" : "h-8", className)}>
        <span className={cn("truncate", !sel && "text-muted")}>{sel?.label ?? placeholder ?? ""}</span>
        <ChevronDown size={16} aria-hidden className="shrink-0 text-muted" />
      </button>
      <Popover anchor={btn} open={open} onClose={() => { setOpen(false); setQ(""); }} width="anchor" className="min-w-[180px]">
        {opts.length >= 8 && (
          <label className="mb-1 flex h-8 items-center gap-2 border-b border-line px-2 text-sm">
            <Search size={15} aria-hidden className="text-muted" />
            <input autoFocus value={q} onChange={(e) => { setQ(e.target.value); setHi(0); }} onKeyDown={key}
              aria-label="Filter the choices" placeholder="Search" className="w-full bg-transparent outline-none placeholder:text-muted" />
          </label>)}
        <div ref={list} role="listbox" aria-label={aria["aria-label"] ?? title} tabIndex={-1} onKeyDown={key}
          className="max-h-[300px] overflow-y-auto">
          {shown.map((o, i) => {
            const head = o.group && (i === 0 || shown[i - 1].group !== o.group) ? o.group : undefined;
            return (
              <div key={`${o.group ?? ""}|${o.value}`}>
                {head && <p className="panel-title sticky top-0 bg-surface px-2 pb-1 pt-2">{head}</p>}
                <div role="option" data-i={i} aria-selected={o.value === cur} aria-disabled={o.disabled}
                  onMouseEnter={() => setHi(i)} onClick={() => pick(o)}
                  className={cn("flex h-8 cursor-pointer items-center gap-2 rounded-inner px-2 text-sm",
                    i === hi && "bg-paper-2", o.disabled && "cursor-default opacity-40")}>
                  <span className="min-w-0 flex-1 truncate">{o.label}</span>
                  {o.value === cur && <Check size={15} aria-hidden className="text-ink-2" />}
                </div>
              </div>);
          })}
          {!shown.length && <p className="px-2 py-2 text-xs text-muted">Nothing matches.</p>}
        </div>
      </Popover>
    </>
  );
}

/* ---------------------------------------------------------------- Time and date fields */

const field = "h-8 w-full rounded-control border border-line bg-surface px-2.5 text-sm text-ink placeholder:text-muted " +
  "focus:border-accent focus:shadow-[inset_0_-1px_0_var(--color-accent)] focus:outline-none disabled:opacity-50";

/** "1:30 pm", "13:30", "1330", "9" -> "13:30" (null when it cannot be read). */
export function parseTime(text: string): string | null {
  const t = text.trim().toLowerCase().replaceAll(".", "");
  if (!t) return "";
  const m = /^(\d{1,2})(?::?(\d{2}))?\s*(am|pm|a|p)?$/.exec(t);
  if (!m) return null;
  let h = Number(m[1]);
  const min = Number(m[2] ?? 0);
  const ap = m[3];
  if (ap) { if (h < 1 || h > 12) return null; h = (h % 12) + (ap.startsWith("p") ? 12 : 0); }
  if (h > 23 || min > 59) return null;
  return `${String(h).padStart(2, "0")}:${String(min).padStart(2, "0")}`;
}

interface FieldProps {
  id?: string; value?: string; defaultValue?: string; onChange?: (e: ChangeEvent<HTMLInputElement>) => void;
  onValueChange?: (v: string) => void; onBlur?: (e: { target: { value: string } }) => void; className?: string;
  disabled?: boolean; required?: boolean; placeholder?: string; "aria-label"?: string; title?: string; name?: string;
  min?: string; max?: string; autoFocus?: boolean;
}

function emit(p: FieldProps, v: string) {
  p.onValueChange?.(v);
  p.onChange?.({ target: { value: v, name: p.name }, currentTarget: { value: v } } as unknown as ChangeEvent<HTMLInputElement>);
}

/** A time field in the user's own clock. Type "9:30", "930" or "2 pm"; the value is "HH:MM" (24 h) like the native
 *  field, so it swaps in place. Enter keeps it, Esc puts the last value back. It never clips. */
/** Times the picker offers: every 15 minutes of the day. */
const TIME_SLOTS = Array.from({ length: 96 }, (_, i) => `${String(Math.floor(i / 4)).padStart(2, "0")}:${String((i % 4) * 15).padStart(2, "0")}`);

/** A time field (ADR-071): type a time ("9:30", "2 pm") or pick one from the list that opens under it, every 15 minutes,
 *  scrolled to the chosen or the next time. Arrow keys move in the list, Enter picks, Esc closes. Value "HH:MM". */
export function TimeInput(p: FieldProps) {
  const controlled = p.value !== undefined;
  const base = controlled ? p.value! : (p.defaultValue ?? "");
  const [text, setText] = useState(() => formatTime(base));
  const [last, setLast] = useState(base);
  const [bad, setBad] = useState(false);
  const [seen, setSeen] = useState(p.value);
  const [open, setOpen] = useState(false);
  const [hi, setHi] = useState(-1);
  const list = useRef<HTMLUListElement>(null);
  const lid = useId();
  if (controlled && p.value !== seen) { setSeen(p.value); setText(formatTime(p.value!)); setLast(p.value!); }
  const commit = () => {
    const v = parseTime(text);
    if (v === null) { setBad(true); return last; }
    setBad(false);
    setText(formatTime(v));
    if (v !== last) { setLast(v); emit(p, v); }
    return v;
  };
  const pick = (v: string) => { setText(formatTime(v)); setBad(false); setOpen(false); if (v !== last) { setLast(v); emit(p, v); } };
  const startAt = () => {
    const cur = parseTime(text) || last;
    if (cur) return Math.max(0, TIME_SLOTS.findIndex((t) => t >= cur));
    const n = new Date();
    return Math.min(95, Math.ceil((n.getHours() * 60 + n.getMinutes()) / 15));
  };
  useLayoutEffect(() => {
    if (!open || hi < 0) return;
    const el = list.current?.children[hi] as HTMLElement | undefined;
    if (el && list.current) list.current.scrollTop = el.offsetTop - list.current.clientHeight / 2 + el.offsetHeight / 2;
  }, [open, hi]);
  return (
    <div className={cn("relative", p.className?.match(/\bw-\S+/)?.[0] ?? "min-w-[7.5rem]")}>
      <input id={p.id} name={p.name} type="text" inputMode="numeric" autoComplete="off" value={text} disabled={p.disabled}
        required={p.required} autoFocus={p.autoFocus} aria-label={p["aria-label"]} aria-invalid={bad || undefined}
        role="combobox" aria-expanded={open} aria-controls={lid} aria-autocomplete="list"
        placeholder={p.placeholder ?? (is12h() ? "9:00 a.m." : "09:00")} title={p.title ?? "Type a time (9:30, 2 pm) or pick one"}
        onFocus={() => { setHi(startAt()); setOpen(true); }}
        onClick={() => { if (!open) { setHi(startAt()); setOpen(true); } }}
        onChange={(e) => {
          setText(e.target.value);
          const v = parseTime(e.target.value);
          if (v) setHi(Math.max(0, TIME_SLOTS.findIndex((t) => t >= v)));
          // typing a whole time (as a test fills "12:30") counts at once, like the native field
          if (v !== null && v !== "" && /\d:\d\d|[ap]\.?m?\.?$/i.test(e.target.value.trim()) && v !== last) { setLast(v); emit(p, v); }
        }}
        onBlur={() => { setOpen(false); const v = commit(); p.onBlur?.({ target: { value: v } }); }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown" || e.key === "ArrowUp") {
            e.preventDefault();
            if (!open) { setOpen(true); setHi(startAt()); return; }
            setHi((h) => Math.max(0, Math.min(95, (h < 0 ? startAt() : h) + (e.key === "ArrowDown" ? 1 : -1))));
          } else if (e.key === "Enter") {
            const v = parseTime(text);
            if (open && hi >= 0 && !v) { e.preventDefault(); pick(TIME_SLOTS[hi]); } else { commit(); setOpen(false); }
          } else if (e.key === "Escape") { if (open) { e.stopPropagation(); setOpen(false); } else { setText(formatTime(last)); setBad(false); } }
        }}
        className={cn(field, "tabular pr-8", bad && "border-danger", p.className)} />
      <Clock3 size={16} aria-hidden className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 text-muted" />
      {open && !p.disabled && (
        <ul ref={list} id={lid} role="listbox" aria-label="Times"
          className="absolute left-0 top-full z-50 mt-1 max-h-60 w-full min-w-[8.5rem] overflow-y-auto rounded-row border border-line bg-surface p-1 shadow-raised">
          {TIME_SLOTS.map((t, i) => (
            <li key={t} role="option" aria-selected={i === hi}
              onMouseDown={(e) => { e.preventDefault(); pick(t); }} onMouseEnter={() => setHi(i)}
              className={cn("tabular flex h-8 cursor-pointer items-center rounded-control px-2.5 text-sm",
                i === hi ? "bg-accent-soft font-semibold text-ink" : "text-ink-2", t === last && "text-today")}>{formatTime(t)}</li>))}
        </ul>)}
    </div>
  );
}

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

/** A date field: the date in words, a month grid on click. Value "YYYY-MM-DD" ("" = none), like the native field. */
export function DateInput(p: FieldProps & { clearable?: boolean }) {
  const controlled = p.value !== undefined;
  const [own, setOwn] = useState(p.defaultValue ?? "");
  const cur = controlled ? p.value! : own;
  const [open, setOpen] = useState(false);
  const [btn, setBtn] = useState<HTMLButtonElement | null>(null);
  const monthOf = (v: string) => { const d = v ? new Date(`${v}T00:00`) : new Date(); return new Date(d.getFullYear(), d.getMonth(), 1); };
  const [month, setMonth] = useState(() => monthOf(cur));
  const set = (v: string) => { setOwn(v); emit(p, v); p.onBlur?.({ target: { value: v } }); setOpen(false); btn?.focus(); };
  const first = (month.getDay() + 6) % 7;
  const days = Array.from({ length: 42 }, (_, i) => new Date(month.getFullYear(), month.getMonth(), i - first + 1));
  const today = iso(new Date());
  return (
    <>
      <button ref={setBtn} id={p.id} type="button" disabled={p.disabled} aria-haspopup="dialog" aria-expanded={open}
        aria-label={p["aria-label"]} title={p.title} onClick={() => { if (!open) setMonth(monthOf(cur)); setOpen((o) => !o); }}
        className={cn(field, "flex cursor-pointer items-center justify-between text-left", p.className)}>
        <span className={cn("truncate", !cur && "text-muted")}>{cur ? formatDate(cur) : (p.placeholder ?? "No date")}</span>
        <ChevronDown size={16} aria-hidden className="shrink-0 text-muted" />
      </button>
      <Popover anchor={btn} open={open} onClose={() => setOpen(false)} width={252} className="p-2">
        <div role="dialog" aria-label="Choose a date">
          <div className="mb-1 flex items-center justify-between">
            <IconButton label="Previous month" onClick={() => setMonth(new Date(month.getFullYear(), month.getMonth() - 1, 1))}><ChevronLeft size={16} aria-hidden /></IconButton>
            <span className="text-sm font-semibold">{month.toLocaleDateString(undefined, { month: "long", year: "numeric" })}</span>
            <IconButton label="Next month" onClick={() => setMonth(new Date(month.getFullYear(), month.getMonth() + 1, 1))}><ChevronRight size={16} aria-hidden /></IconButton>
          </div>
          <div className="grid grid-cols-7 text-center text-2xs text-muted">
            {["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"].map((d) => <span key={d} className="py-1">{d}</span>)}
          </div>
          <div className="grid grid-cols-7 gap-px">
            {days.map((d) => {
              const v = iso(d);
              const out = d.getMonth() !== month.getMonth();
              const off = (p.min && v < p.min) || (p.max && v > p.max);
              return (
                <button key={v} type="button" disabled={!!off} onClick={() => set(v)} aria-label={formatDate(v, "long")}
                  aria-current={v === today ? "date" : undefined}
                  className={cn("tabular h-8 cursor-pointer rounded-inner font-mono text-xs hover:bg-paper-2 disabled:opacity-30",
                    out && "text-muted", v === cur && "bg-accent-soft font-semibold text-ink",
                    v === today && "font-bold text-today underline decoration-2 underline-offset-4")}>{d.getDate()}</button>);
            })}
          </div>
          <div className="mt-1 flex justify-between border-t border-line pt-1">
            <button type="button" className="h-7 cursor-pointer rounded-control px-2 text-xs font-semibold hover:bg-paper-2" onClick={() => set(today)}>Today</button>
            {(p.clearable ?? !p.required) && cur && <button type="button" className="h-7 cursor-pointer rounded-control px-2 text-xs text-muted hover:bg-paper-2" onClick={() => set("")}>Clear</button>}
          </div>
        </div>
      </Popover>
    </>
  );
}

/** A date and a time together ("YYYY-MM-DDTHH:MM"), for a native datetime-local field. */
export function DateTimeInput({ value, onChange, id, className, ...rest }: Omit<FieldProps, "onValueChange"> & { value: string }) {
  const [d, t] = (value || "T").split("T");
  const out = (nd: string, nt: string) => onChange?.({ target: { value: nd ? `${nd}T${nt || "09:00"}` : "" } } as unknown as ChangeEvent<HTMLInputElement>);
  return (
    <span className={cn("flex gap-2", className)}>
      <DateInput id={id} value={d} onValueChange={(v) => out(v, t)} {...rest} />
      <TimeInput value={(t || "").slice(0, 5)} onValueChange={(v) => out(d, v)} aria-label="Time" className="w-32 shrink-0" />
    </span>
  );
}
