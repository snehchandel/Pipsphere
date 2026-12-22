import { Check, Download, Loader2, Volume2 } from "lucide-react";
import { useRef, useState } from "react";
import { api } from "../api/client";
import { useLive } from "../api/live";
import { useVoicePack } from "../lib/voicePack";
import { cn } from "../lib/utils";
import { Button } from "./ui/button";

/* "Add a voice": one click, wherever something could be spoken and there is no voice yet. Gone once a voice is there
   (unless it was just added, or `keep`: the setup shows that it is ready). */
export function VoiceOffer({ why, onlyWanted, keep, className }: {
  why: string; onlyWanted?: boolean; keep?: boolean; className?: string;
}) {
  const { run } = useLive();
  const { v, busy, changed } = useVoicePack();
  const [added, setAdded] = useState(false);
  const audio = useRef<HTMLAudioElement>(null);
  if (!v || (!v.supported && !v.ready)) return null;
  if (v.ready ? !added && !keep : onlyWanted && !v.wanted && !added && !busy) return null;
  const pct = v.total_mb ? Math.min(100, Math.round((v.done_mb / v.total_mb) * 100)) : 0;
  return (
    <div role="group" aria-label="Add a voice" className={cn("flex flex-wrap items-center gap-3 rounded-row border border-line px-3 py-2 text-left", className)}>
      <Volume2 size={20} className="shrink-0" aria-hidden />
      <div className="min-w-48 flex-1" role="status">
        <p className="text-sm font-semibold text-ink">{v.ready ? "Voice ready" : "Add a voice"}</p>
        {busy ? (
          <>
            <div className="mt-1 h-2 overflow-hidden rounded-full bg-paper-2"><div className="h-2 bg-accent" style={{ width: `${pct}%` }} /></div>
            <p className="mt-1 text-xs text-muted">{v.state === "unpacking" ? "Almost done…" : `Downloading… ${v.done_mb} of ${v.total_mb} MB. You can go on meanwhile.`}</p>
          </>
        ) : v.ready ? null : <p className="text-xs text-muted">{why} A free {v.total_mb} MB download.</p>}
        {v.state === "error" && <p role="alert" className="mt-1 text-xs text-danger">Download failed: {v.error}</p>}
      </div>
      {v.ready ? (
        <>
          <Button size="sm" onClick={() => { if (audio.current) { audio.current.src = api.sayWavUrl("Hi, this is Pipsphere."); void audio.current.play(); } }}>
            <Volume2 size={16} aria-hidden /> Hear it</Button>
          <Check size={18} className="text-ok" aria-hidden />
        </>
      ) : busy ? <Loader2 size={18} className="animate-spin" aria-hidden />
        : <Button size="sm" onClick={async () => { setAdded(true); await run(() => api.installVoicePack()); changed(); }}>
          <Download size={16} aria-hidden /> {v.state === "error" ? "Try again" : "Download"}</Button>}
      <audio ref={audio} className="hidden" />
    </div>
  );
}
