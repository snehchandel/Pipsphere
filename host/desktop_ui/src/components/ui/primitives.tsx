import type { HTMLAttributes, InputHTMLAttributes, LabelHTMLAttributes, ReactNode, Ref, SelectHTMLAttributes,
  TextareaHTMLAttributes } from "react";
import { cn } from "../../lib/utils";

export function Card({ className, ...p }: HTMLAttributes<HTMLElement>) {
  return <section className={cn("rounded-[var(--radius-card)] bg-surface p-5 shadow-card",
    className)} {...p} />;
}

export function CardTitle({ children, aside, id }: { children: ReactNode; aside?: ReactNode; id?: string }) {
  return (
    <div className="mb-3 flex items-center justify-between gap-3">
      <h2 id={id} className="text-base font-bold text-ink">{children}</h2>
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

/** Tags are flat fills with a short radius, so they never look like pills or buttons (BRAND.md §2). */
export function Badge({ tone = "neutral", className, ...p }: HTMLAttributes<HTMLSpanElement> & { tone?: Tone }) {
  return <span className={cn("inline-flex items-center gap-1 rounded-[var(--radius-tag)] px-2 py-0.5 text-xs font-semibold",
    TONES[tone], className)} {...p} />;
}

const field = "w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm text-ink placeholder:text-muted " +
  "focus:border-accent focus:outline-none";

export function Input({ className, ...p }: InputHTMLAttributes<HTMLInputElement> & { ref?: Ref<HTMLInputElement> }) {
  return <input className={cn(field, "h-10", className)} {...p} />;
}

export function Textarea({ className, ...p }: TextareaHTMLAttributes<HTMLTextAreaElement> & { ref?: Ref<HTMLTextAreaElement> }) {
  return <textarea className={cn(field, "min-h-24 resize-y leading-relaxed", className)} {...p} />;
}

export function Select({ className, ...p }: SelectHTMLAttributes<HTMLSelectElement>) {
  return <select className={cn(field, "h-10", className)} {...p} />;
}

export function Label({ className, ...p }: LabelHTMLAttributes<HTMLLabelElement>) {
  return <label className={cn("mb-1 block text-[13px] font-semibold text-ink-2", className)} {...p} />;
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="rounded-lg bg-paper-2 px-4 py-6 text-center text-sm text-muted">{children}</p>;
}

/* Kind marks (docs/BRAND.md §3): every item shows what it is with the same small mark everywhere, in the colour of
   its pastel card. */
export type Kind = "task" | "reminder" | "alarm" | "event" | "done" | "parked";
const KIND_DOT: Record<Kind, string> = {
  task: "rounded-[3px] bg-tint-task-sub",
  reminder: "rounded-full bg-tint-reminder-sub",
  alarm: "rounded-full border-2 border-tint-alarm-sub",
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
  const fill = tone === "ok" ? "fill-ok" : "fill-timer";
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
        <span className="tabular font-mono font-semibold leading-none tracking-tight" style={{ fontSize: size * 0.16 }}>
          {label}</span>
        <span className="meta mt-0.5 !text-[10px]">{caption ?? (running ? "left" : "paused")}</span>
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

/** Section heading with a count chip ("Today  3"): sentence case, no tracked-out capitals (BRAND.md §4). */
export function SectionTitle({ title, count, aside }: { title: string; count?: number; aside?: ReactNode }) {
  return (
    <div className="mb-3 flex items-center gap-2">
      <h2 className="text-lg font-bold text-ink">{title}</h2>
      {count !== undefined && <span className="tabular rounded-[var(--radius-tag)] bg-paper-2 px-2 py-px text-xs font-semibold text-muted">{count}</span>}
      {aside && <span className="ml-auto">{aside}</span>}
    </div>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: string; actions?: ReactNode }) {
  return (
    <header className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-[28px] font-bold leading-tight text-ink">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-muted">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </header>
  );
}

/** The Today page's panel (BRAND.md §6): a large white panel on the paper page, generous padding. */
export function Sheet({ className, ...p }: HTMLAttributes<HTMLElement>) {
  return <section className={cn("flex min-w-0 flex-col rounded-[var(--radius-card)] bg-surface p-6 text-ink sm:p-7",
    className)} {...p} />;
}

/* The focus treatment (BRAND.md §5 "Focus items"): each tab's single most important item gets one signal colour (the
   today red), its number or time as the hero readout in tabular mono, a lit indicator and a meter for the time gone
   or left. Everything around it stays quiet. TimeGrid's today column is the reference. */

/** A lit key: a small solid dot in the signal red with a soft halo. `off` = the same dot unlit (an outline). */
export function LitDot({ off = false, className, label }: { off?: boolean; className?: string; label?: string }) {
  return <span role={label ? "img" : undefined} aria-label={label} aria-hidden={label ? undefined : true}
    className={cn("inline-block h-2.5 w-2.5 shrink-0 rounded-full",
      off ? "border-2 border-line-strong" : "bg-today ring-[3px] ring-today-soft", className)} />;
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
    <div data-testid={testId} className={cn("rounded-[18px] bg-paper-2 px-5 py-4", className)}>
      <p className="flex items-center gap-2 text-[13px] font-semibold text-today"><LitDot /> {label}</p>
      <div className="mt-2 flex flex-wrap items-end gap-x-5 gap-y-2">
        <p className="tabular font-mono text-[40px] font-semibold leading-none tracking-tight text-ink">{hero}
          {unit && <span className="ml-1.5 font-sans text-[15px] font-semibold tracking-normal text-muted">{unit}</span>}</p>
        <div className="min-w-0 flex-1 pb-0.5">
          {title && (onOpen
            ? <button type="button" onClick={onOpen} className="block max-w-full text-left text-[17px] font-bold leading-snug text-ink [overflow-wrap:anywhere] hover:underline">{title}</button>
            : <p className="text-[17px] font-bold leading-snug text-ink [overflow-wrap:anywhere]">{title}</p>)}
          {caption && <p className="tabular mt-0.5 text-[13px] text-muted">{caption}</p>}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
      {meter !== undefined && <Meter className="mt-3" value={meter} label={meterLabel ?? label} tone={meterTone} />}
    </div>
  );
}
