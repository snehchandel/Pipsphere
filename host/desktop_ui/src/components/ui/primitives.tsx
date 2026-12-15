import type { HTMLAttributes, InputHTMLAttributes, LabelHTMLAttributes, ReactNode, Ref, SelectHTMLAttributes,
  TextareaHTMLAttributes } from "react";
import { cn } from "../../lib/utils";
import { Select as CustomSelect } from "./controls";
import type { SelectProps } from "./controls";
import { TopBar } from "./shell";

/** A panel (DESIGN v3 §4.5): 12 px corners and padding on the page. */
export function Card({ className, ...p }: HTMLAttributes<HTMLElement>) {
  return <section className={cn("rounded-panel bg-surface p-3 shadow-card",
    className)} {...p} />;
}

/** A panel's one-line header: 12 px uppercase muted title, actions on the right (DESIGN v3 §5.4). */
export function CardTitle({ children, aside, id }: { children: ReactNode; aside?: ReactNode; id?: string }) {
  return (
    <div className="mb-2 flex min-h-7 items-center justify-between gap-3">
      <h2 id={id} className="panel-title">{children}</h2>
      {aside}
    </div>
  );
}

type Tone = "neutral" | "accent" | "ok" | "ink";
const TONES: Record<Tone, string> = {
  neutral: "bg-paper-2 text-ink-2",
  accent: "bg-accent-soft text-accent-ink",
  ok: "bg-ok-soft text-ok",
  ink: "bg-ink text-paper",
};

/** The one pill style (DESIGN v3 §6): a soft tint, matching text, a 1 px translucent border, 20 px tall. */
export function Badge({ tone = "neutral", className, ...p }: HTMLAttributes<HTMLSpanElement> & { tone?: Tone }) {
  return <span className={cn("inline-flex h-5 items-center gap-1 rounded-full border border-current/15 px-2 text-2xs font-semibold",
    TONES[tone], className)} {...p} />;
}

/* Inputs (DESIGN v3 §6): a 1 px line at rest, a 2 px accent line on focus. */
const field = "w-full rounded-control border border-line bg-surface px-2.5 py-1.5 text-sm text-ink placeholder:text-muted " +
  "focus:border-accent focus:shadow-[inset_0_-1px_0_var(--color-accent)] focus:outline-none";

export function Input({ className, ...p }: InputHTMLAttributes<HTMLInputElement> & { ref?: Ref<HTMLInputElement> }) {
  return <input className={cn(field, "h-8", className)} {...p} />;
}

export function Textarea({ className, ...p }: TextareaHTMLAttributes<HTMLTextAreaElement> & { ref?: Ref<HTMLTextAreaElement> }) {
  return <textarea className={cn(field, "min-h-24 resize-y leading-relaxed", className)} {...p} />;
}

/** The app's select (custom, `components/ui/controls.tsx`); takes `<option>` children like the native one. */
export function Select({ className, ...p }: Omit<SelectHTMLAttributes<HTMLSelectElement>, "onChange" | "value" | "defaultValue" | "size"> & SelectProps) {
  return <CustomSelect className={className} {...(p as SelectProps)} />;
}

export function Label({ className, ...p }: LabelHTMLAttributes<HTMLLabelElement>) {
  return <label className={cn("mb-1 block text-xs font-semibold text-ink-2", className)} {...p} />;
}

/** An empty list: one muted line, never a big box (DESIGN v3 §5.4). */
export function Empty({ children }: { children: ReactNode }) {
  return <p className="px-2 py-2 text-sm text-muted">{children}</p>;
}

/* Kind marks (docs/BRAND.md §3): every item shows what it is with the same small mark everywhere, in the colour of
   its pastel card. */
export type Kind = "task" | "reminder" | "alarm" | "event" | "done" | "parked";
const KIND_DOT: Record<Kind, string> = {
  task: "rounded-inner bg-tint-task-sub",
  reminder: "rounded-full bg-tint-reminder-sub",
  alarm: "rounded-full border border-tint-alarm-sub",
  event: "rounded-full bg-event",
  done: "rounded-full bg-ok",
  parked: "rounded-full border-[1.5px] border-muted",
};

export function KindDot({ kind, className }: { kind: Kind; className?: string }) {
  return <span aria-hidden className={cn("inline-block h-2.5 w-2.5 shrink-0", KIND_DOT[kind], className)} />;
}

/** The timer ring (BRAND.md §5): a 2 px track and a 4 px accent arc that empties as the step runs, the time left in
    the middle in mono tabular figures. */
/** The time left as a pie (BRAND.md §5): a solid wedge in the timer orange that shrinks back to twelve o'clock as the
 *  step runs, over an instrument face of 60 ticks (every fifth one longer) and a thin index line at the wedge's edge.
 *  `hub` puts the time in the middle on a disc in the card's colour (small dials); without it the pie is whole. */
export function PieTimer({ remainingMs, totalMs, size = 104, tone = "timer", hub, hubClass = "fill-surface", ariaLabel }: {
  remainingMs: number; totalMs: number; size?: number; tone?: "timer" | "ok" | "idle"; hub?: ReactNode;
  hubClass?: string; ariaLabel?: string;
}) {
  const left = totalMs > 0 ? Math.max(0, Math.min(1, remainingMs / totalMs)) : 0;
  const R = 40;
  const a = left * 2 * Math.PI;
  const x = 50 + R * Math.sin(a);
  const y = 50 - R * Math.cos(a);
  // the running pie carries the live gradient (G2); a break is green; idle is flat
  const fill = tone === "ok" ? "fill-ok" : "fill-[url(#pip-live)]";
  const ticks = Array.from({ length: 60 }, (_, i) => {
    const t = (i / 60) * 2 * Math.PI;
    const major = i % 5 === 0;
    const r0 = major ? 43 : 45.5;
    return <line key={i} x1={50 + r0 * Math.sin(t)} y1={50 - r0 * Math.cos(t)} x2={50 + 48 * Math.sin(t)}
      y2={50 - 48 * Math.cos(t)} className={major ? "stroke-ink-2" : "stroke-line-strong"} strokeWidth={major ? 1.1 : 0.6} />;
  });
  return (
    <div className="relative shrink-0" style={{ width: size, height: size }} role="img"
      aria-label={ariaLabel ?? `${Math.round(left * 100)} percent of the step left`}>
      <svg viewBox="0 0 100 100" className="h-full w-full" aria-hidden>
        {ticks}
        <defs><linearGradient id="pip-live" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" style={{ stopColor: "var(--live-a)" }} /><stop offset="1" style={{ stopColor: "var(--live-b)" }} /></linearGradient></defs>
        <circle cx="50" cy="50" r={R} className="fill-paper-2" />
        {tone !== "idle" && left > 0 && (left >= 0.9995
          ? <circle cx="50" cy="50" r={R} className={fill} />
          : <path d={`M50 50 L50 ${50 - R} A${R} ${R} 0 ${left > 0.5 ? 1 : 0} 1 ${x} ${y} Z`} className={fill} />)}
        {tone !== "idle" && left > 0 && left < 0.9995 && (
          <line x1="50" y1="50" x2={x} y2={y} className="stroke-ink" strokeWidth="1.2" />)}
        {hub ? <circle cx="50" cy="50" r="30" className={hubClass} /> : <circle cx="50" cy="50" r="2.6" className="fill-ink" />}
      </svg>
      {hub && <div className="absolute inset-0 flex flex-col items-center justify-center">{hub}</div>}
    </div>
  );
}

export function Dial({ remainingMs, totalMs, running, label, size = 104, ariaLabel = "Time remaining", caption, tone,
  hubClass }: {
  remainingMs: number; totalMs: number; running: boolean; label: string; size?: number; ariaLabel?: string;
  caption?: string; tone?: "timer" | "ok" | "idle"; hubClass?: string;
}) {
  return (
    <PieTimer remainingMs={remainingMs} totalMs={totalMs} size={size} tone={tone} hubClass={hubClass}
      ariaLabel={`${ariaLabel}: ${label}`} hub={<>
        <span className="tabular font-mono font-semibold leading-none" style={{ fontSize: size * 0.16 }}>
          {label}</span>
        <span className="meta mt-0.5 !text-xs">{caption ?? (running ? "left" : "paused")}</span>
      </>} />
  );
}

/** A task's steps as short bars: done = ok, current = accent, to come = line (BRAND.md §5). */
export function StepBars({ total, current }: { total: number; current: number }) {
  return (
    <div className="flex gap-1" role="img" aria-label={`Step ${current + 1} of ${total}`}>
      {Array.from({ length: total }, (_, i) => (
        <span key={i} className={cn("h-1.5 flex-1 rounded-full",
          i < current ? "bg-ok" : i === current ? "bg-accent" : "bg-line")} />
      ))}
    </div>
  );
}

/** A group header inside a list ("OVERDUE 4"): the panel-title style with a muted count (DESIGN v3 §4.3, I4). */
export function SectionTitle({ title, count, aside }: { title: string; count?: number; aside?: ReactNode }) {
  return (
    <div className="flex h-8 items-center gap-2 px-1">
      <h2 className="panel-title">{title}</h2>
      {count !== undefined && <span className="tabular font-mono text-xs text-muted">{count}</span>}
      {aside && <span className="ml-auto flex items-center gap-1">{aside}</span>}
    </div>
  );
}

/** A view's title: goes into the shell's top bar (DESIGN v3 §5.2). The subtitle becomes the title's tooltip. */
export function PageHeader({ title, subtitle, actions, meta, tabs, primary }: {
  title: string; subtitle?: string; actions?: ReactNode; meta?: ReactNode; tabs?: ReactNode; primary?: ReactNode;
}) {
  return <TopBar title={title} meta={meta} tip={subtitle} tabs={tabs} primary={primary}>{actions}</TopBar>;
}

/** A panel (DESIGN v3 §4.5): 12 px corners, 12 px padding. */
export function Sheet({ className, ...p }: HTMLAttributes<HTMLElement>) {
  return <section className={cn("flex min-w-0 flex-col rounded-panel bg-surface p-3 text-ink",
    className)} {...p} />;
}

/* The focus treatment (BRAND.md §5 "Focus items"): each tab's single most important item gets one signal colour (the
   today red), its number or time as the hero readout in tabular mono, a lit indicator and a meter for the time gone
   or left. Everything around it stays quiet. TimeGrid's today column is the reference. */

/** A lit key: a small solid dot in the signal red with a soft halo. `off` = the same dot unlit (an outline). */
export function LitDot({ off = false, className, label }: { off?: boolean; className?: string; label?: string }) {
  return <span role={label ? "img" : undefined} aria-label={label} aria-hidden={label ? undefined : true}
    className={cn("inline-block h-2.5 w-2.5 shrink-0 rounded-full",
      off ? "border border-line-strong" : "bg-today ring-[3px] ring-today-soft", className)} />;
}

/** A flat meter: a track in `line` and a fill in the signal red (or `ok` when it means progress done). */
export function Meter({ value, label, tone = "today", className }: {
  value: number; label: string; tone?: "today" | "ok" | "ink"; className?: string;
}) {
  const v = Math.max(0, Math.min(1, Number.isFinite(value) ? value : 0));
  return (
    <div role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(v * 100)}
      className={cn("h-1.5 w-full overflow-hidden rounded-full bg-line", className)}>
      <div className={cn("h-full rounded-full", tone === "ok" ? "bg-ok" : tone === "ink" ? "bg-ink" : "bg-today")}
        style={{ width: `${v * 100}%` }} />
    </div>
  );
}

/** The focus block: lit dot + label, the hero number, what it is, a meter, and its actions. */
export function FocusReadout({ label, hero, unit, title, caption, meter, meterLabel, meterTone, actions, onOpen,
  className, testId = "focus-readout" }: {
  label: string; hero: ReactNode; unit?: ReactNode; title?: ReactNode; caption?: ReactNode; meter?: number;
  meterLabel?: string; meterTone?: "today" | "ok" | "ink"; actions?: ReactNode; onOpen?: () => void; className?: string;
  testId?: string;
}) {
  return (
    <div data-testid={testId} className={cn("lit rounded-row bg-surface px-3 py-2", className)}>
      <p className="flex items-center gap-2 text-xs font-semibold text-today"><LitDot /> {label}</p>
      <div className="mt-2 flex flex-wrap items-end gap-x-5 gap-y-2">
        <p className="tabular font-mono text-xl font-semibold leading-none text-ink">{hero}
          {unit && <span className="ml-1.5 font-sans text-sm font-semibold tracking-normal text-muted">{unit}</span>}</p>
        <div className="min-w-0 flex-1 pb-0.5">
          {title && (onOpen
            ? <button type="button" onClick={onOpen} className="block max-w-full truncate text-left text-sm font-semibold text-ink hover:underline">{title}</button>
            : <p className="truncate text-sm font-semibold text-ink">{title}</p>)}
          {caption && <p className="tabular mt-0.5 text-xs text-muted">{caption}</p>}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
      {meter !== undefined && <Meter className="mt-3" value={meter} label={meterLabel ?? label} tone={meterTone} />}
    </div>
  );
}
