import type { LucideIcon } from "lucide-react";
import { Pause, Play } from "lucide-react";
import { forwardRef, useEffect, useRef, useState } from "react";
import type { HTMLAttributes, ReactNode, RefObject } from "react";
import { formatDuration } from "../../lib/format";
import { cn } from "../../lib/utils";
import { Select } from "./controls";

/* The one list row (DESIGN v3 §6, ADR-071), 44 px, one line:
   [kind icon] [title ... truncates] [source pill] [<=2 tags +n] [hover actions] [icon columns] [time] [tick box]
   (owner: the kind icon leads, the tick box closes the row in its own column; `tick={null}` keeps the column empty)
   Actions appear on hover or keyboard focus BESIDE the time, never over it. The row's key action (Focus on a task,
   Snooze on a reminder) is a RowAction with `primary`: the one lit key on the row (BRAND.md §3a, the hardware-key
   rule). The one active row of a view is `lit` (G5). */

export interface RowIcon { icon: LucideIcon; label: string; tone?: "danger" | "muted" | "ok" | "today" }

/** A row's action key. `primary` = the one that matters on this row: an orange key with its label. */
export function RowAction({ icon: Icon, label, text, onClick, primary, tone, disabled, title }: {
  icon: LucideIcon; label: string; text?: string; onClick: () => void; primary?: boolean; tone?: "danger"; disabled?: boolean; title?: string;
}) {
  return (
    <button type="button" aria-label={label} title={title ?? label} disabled={disabled}
      onClick={(e) => { e.stopPropagation(); onClick(); }}
      className={cn("inline-flex h-8 shrink-0 cursor-pointer items-center justify-center gap-1.5 rounded-control text-sm font-semibold transition-[background-color,transform,box-shadow] active:scale-[0.96] disabled:cursor-default disabled:opacity-40",
        primary ? "key-primary px-3"
          : cn("w-8 text-muted hover:bg-surface hover:text-ink hover:shadow-card", tone === "danger" && "hover:text-danger"))}>
      <Icon size={primary ? 16 : 18} aria-hidden strokeWidth={primary ? 2.4 : 2} />{primary && <span>{text ?? label.split(" ")[0]}</span>}
    </button>
  );
}

export const ListRow = forwardRef<HTMLLIElement, Omit<HTMLAttributes<HTMLLIElement>, "title"> & {
  check?: ReactNode; title: ReactNode; titleText?: string; onOpen?: () => void; tags?: string[]; icons?: (RowIcon | null | false | undefined | "" | 0)[];
  time?: ReactNode; timeTone?: "danger" | "today" | "muted"; actions?: ReactNode; lit?: boolean; selected?: boolean;
  done?: boolean; sub?: ReactNode; as?: "li" | "div"; leading?: ReactNode; pills?: ReactNode; tick?: ReactNode;
}>(function ListRow({ check, title, titleText, onOpen, tags, icons, time, timeTone, actions, lit, selected, done, sub,
  className, leading, pills, tick, ...p }, ref) {
  const hasTick = tick !== undefined;
  const shownTags = (tags ?? []).slice(0, 2);
  const more = (tags?.length ?? 0) - shownTags.length;
  const ic = (icons ?? []).filter(Boolean) as RowIcon[];
  return (
    <li ref={ref} data-listrow="" tabIndex={-1} className={cn("group/row relative flex min-h-11 items-center gap-2.5 rounded-row px-2.5 py-1 outline-none transition-colors focus-visible:bg-paper-2",
      selected ? "bg-accent-soft" : "hover:bg-paper-2", lit && "lit bg-surface", className)} {...p}>
      {leading}
      {check}
      <div className="min-w-0 flex-1">
        {onOpen
          ? <button type="button" onClick={onOpen} title={titleText} className={cn("block w-full min-w-0 cursor-pointer truncate text-left text-sm font-medium",
              done ? "text-done line-through" : "text-ink")}>{title}</button>
          : <p title={titleText} className={cn("truncate text-sm font-medium", done ? "text-done line-through" : "text-ink")}>{title}</p>}
        {sub && <div className="truncate text-xs text-muted">{sub}</div>}
      </div>
      {pills && <span className="hidden shrink-0 items-center gap-1.5 md:flex">{pills}</span>}
      {shownTags.length > 0 && <span className="hidden shrink-0 items-center gap-1 sm:flex">
        {shownTags.map((t) => <span key={t} className="inline-flex h-6 items-center rounded-full bg-paper-2 px-2.5 text-2xs font-medium text-ink-2">#{t}</span>)}
        {more > 0 && <span className="tabular text-2xs text-muted" title={(tags ?? []).slice(2).join(", ")}>+{more}</span>}
      </span>}
      {actions && <span className="row-actions flex shrink-0 items-center gap-1">{actions}</span>}
      <span className="flex shrink-0 items-center gap-2">
        {ic.length > 0 && <span className="flex items-center gap-1.5">
          {ic.map((i) => <i.icon key={i.label} size={16} aria-label={i.label} role="img" className={cn("shrink-0",
            i.tone === "danger" ? "text-danger" : i.tone === "today" ? "text-today" : i.tone === "ok" ? "text-ok" : "text-muted")}>
            <title>{i.label}</title></i.icon>)}
        </span>}
        {time !== undefined && <span className={cn("tabular min-w-[5.75rem] shrink-0 whitespace-nowrap text-right font-mono text-xs",
          timeTone === "danger" ? "font-semibold text-danger" : timeTone === "today" ? "font-semibold text-today" : "text-muted")}>{time}</span>}
        {hasTick && <span className="grid w-[18px] shrink-0 place-items-center">{tick}</span>}
      </span>
    </li>
  );
});

/** A thin meter: a flat track and, while it moves, the live gradient on the filled part (G3). */
export function LiveMeter({ value, label, ok, className }: { value: number; label: string; ok?: boolean; className?: string }) {
  const v = Math.max(0, Math.min(1, Number.isFinite(value) ? value : 0));
  return (
    <div role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(v * 100)}
      className={cn("h-1 w-full overflow-hidden rounded-full bg-line", className)}>
      <div className={cn("h-full rounded-full", v > 0 && (ok ? "bg-grad-live-ok" : "bg-grad-live"))} style={{ width: `${v * 100}%` }} />
    </div>
  );
}

function seekTo(x: HTMLAudioElement, t: number) { x.currentTime = Math.max(0, t); }
function setRate0(x: HTMLAudioElement, r: number) { x.playbackRate = r; }

/** The app's audio player: play, a scrub bar with tabular times, and speed. Replaces the browser control. */
export function AudioPlayer({ src, className, audioRef, onTime, label = "Recording" }: {
  src: string; className?: string; audioRef?: RefObject<HTMLAudioElement | null>; onTime?: (s: number) => void; label?: string;
}) {
  const own = useRef<HTMLAudioElement>(null);
  const a = audioRef ?? own;
  const [t, setT] = useState(0);
  const [d, setD] = useState(0);
  const [on, setOn] = useState(false);
  const [rate, setRate] = useState("1");
  useEffect(() => { if (a.current) setRate0(a.current, Number(rate)); }, [rate, a]);
  return (
    <div className={cn("flex h-8 items-center gap-2 rounded-control bg-paper-2 px-1.5", className)} aria-label={label} role="group">
      <audio ref={a} src={src} preload="metadata" onTimeUpdate={(e) => { setT(e.currentTarget.currentTime); onTime?.(e.currentTarget.currentTime); }}
        onLoadedMetadata={(e) => setD(Number.isFinite(e.currentTarget.duration) ? e.currentTarget.duration : 0)}
        onPlay={() => setOn(true)} onPause={() => setOn(false)} onEnded={() => setOn(false)} />
      <button type="button" aria-label={on ? "Pause" : "Play"} onClick={() => { const x = a.current; if (!x) return; if (x.paused) void x.play(); else x.pause(); }}
        className="grid h-6 w-6 shrink-0 cursor-pointer place-items-center rounded-full bg-surface text-ink hover:bg-accent-soft">
        {on ? <Pause size={14} aria-hidden /> : <Play size={14} aria-hidden className="ml-px" />}</button>
      <span className="tabular w-[6.5rem] shrink-0 font-mono text-2xs text-ink-2">{formatDuration(t)} / {formatDuration(d)}</span>
      <div className="relative h-4 min-w-16 flex-1 cursor-pointer" role="slider" aria-label="Position" aria-valuemin={0}
        aria-valuemax={Math.round(d)} aria-valuenow={Math.round(t)} tabIndex={0}
        onKeyDown={(e) => { const x = a.current; if (!x) return; if (e.key === "ArrowRight") seekTo(x, x.currentTime + 5); if (e.key === "ArrowLeft") seekTo(x, x.currentTime - 5); }}
        onPointerDown={(e) => {
          const box = e.currentTarget.getBoundingClientRect();
          const seek = (cx: number) => { if (a.current && d) seekTo(a.current, Math.max(0, Math.min(1, (cx - box.left) / box.width)) * d); };
          seek(e.clientX);
          const move = (ev: PointerEvent) => seek(ev.clientX);
          const up = () => { window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up); };
          window.addEventListener("pointermove", move); window.addEventListener("pointerup", up);
        }}>
        <span className="absolute inset-x-0 top-1/2 h-1 -translate-y-1/2 rounded-full bg-line" />
        <span className={cn("absolute left-0 top-1/2 h-1 -translate-y-1/2 rounded-full", on ? "bg-grad-live" : "bg-ink-2")} style={{ width: d ? `${(t / d) * 100}%` : 0 }} />
      </div>
      <Select size="sm" aria-label="Speed" value={rate} onValueChange={setRate} className="w-16 shrink-0 border-0 bg-transparent">
        {["0.75", "1", "1.25", "1.5", "2"].map((r) => <option key={r} value={r}>{`${r}×`}</option>)}
      </Select>
    </div>
  );
}

