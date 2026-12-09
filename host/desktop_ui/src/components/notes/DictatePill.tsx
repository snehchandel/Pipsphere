import { Mic } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

/* Dictate into the open page with this PC's microphone. Click to start, "Stop" to finish: the words are written
   into the page. While it listens the pill shows a live waveform (the bars follow your voice) and the time. */

const BARS = 14;
const MAX_SECONDS = 600; // the PC transcribes the whole clip in one go: stop at ten minutes

type Session = { analyser: AnalyserNode; stop: () => Promise<ArrayBuffer>; cancel: () => void };

async function startRecording(): Promise<Session> {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  const ctx = new AudioContext();
  const source = ctx.createMediaStreamSource(stream);
  const analyser = ctx.createAnalyser();
  analyser.fftSize = 128;
  const proc = ctx.createScriptProcessor(4096, 1, 1);
  const chunks: Float32Array[] = [];
  proc.onaudioprocess = (ev) => chunks.push(new Float32Array(ev.inputBuffer.getChannelData(0)));
  source.connect(analyser);
  source.connect(proc);
  proc.connect(ctx.destination);
  const release = async () => {
    proc.disconnect();
    source.disconnect();
    stream.getTracks().forEach((t) => t.stop());
    const rate = ctx.sampleRate;
    await ctx.close();
    return rate;
  };
  return {
    analyser,
    cancel: () => void release(),
    stop: async () => {
      const rate = await release();
      const mono = new Float32Array(chunks.reduce((n, c) => n + c.length, 0));
      let o = 0;
      for (const c of chunks) { mono.set(c, o); o += c.length; }
      const outRate = 16000;
      const outLen = Math.floor(mono.length * outRate / rate);
      const pcm = new Int16Array(outLen);
      for (let i = 0; i < outLen; i++) {
        const s = mono[Math.min(mono.length - 1, Math.floor(i * rate / outRate))] ?? 0;
        pcm[i] = Math.max(-1, Math.min(1, s)) * 0x7fff;
      }
      return pcm.buffer;
    },
  };
}

export function DictatePill({ onAudio, onError }: { onAudio: (pcm: ArrayBuffer) => Promise<void>; onError: (m: string) => void }) {
  const [state, setState] = useState<"idle" | "listening" | "writing">("idle");
  const [secs, setSecs] = useState(0);
  const session = useRef<Session | null>(null);
  const bars = useRef<(HTMLSpanElement | null)[]>([]);

  const finish = useCallback(async () => {
    const s = session.current;
    if (!s) return;
    session.current = null;
    setState("writing");
    try {
      await onAudio(await s.stop());
    } catch (e) {
      onError(e instanceof Error ? e.message : "Couldn't write that down.");
    } finally {
      setState("idle");
    }
  }, [onAudio, onError]);

  const start = async () => {
    try {
      session.current = await startRecording();
      setSecs(0);
      setState("listening");
    } catch {
      onError("Couldn't reach the microphone. Allow it for this app, then try again.");
    }
  };

  // the waveform and the clock run only while listening
  useEffect(() => {
    if (state !== "listening") return;
    const analyser = session.current?.analyser;
    const data = new Uint8Array(analyser?.frequencyBinCount ?? 0);
    let raf = 0;
    const draw = () => {
      analyser?.getByteFrequencyData(data);
      bars.current.forEach((el, i) => {
        if (!el) return;
        const v = (data[Math.min(data.length - 1, 1 + i * 2)] ?? 0) / 255;
        el.style.height = `${Math.round(4 + v * 20)}px`;
      });
      raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw);
    const t0 = Date.now();
    const tick = window.setInterval(() => {
      const n = Math.floor((Date.now() - t0) / 1000);
      setSecs(n);
      if (n >= MAX_SECONDS) void finish();
    }, 250);
    return () => { cancelAnimationFrame(raf); window.clearInterval(tick); };
  }, [state, finish]);
  useEffect(() => () => { session.current?.cancel(); }, []);

  if (state === "idle") {
    return (
      <button type="button" onClick={() => void start()}
        className="inline-flex h-11 cursor-pointer items-center gap-2 rounded-full border border-line-strong bg-surface px-4 text-sm font-semibold text-ink hover:bg-paper-2">
        <Mic size={15} aria-hidden />Dictate into this page</button>);
  }
  return (
    <div role="status" aria-label={state === "listening" ? "Listening" : "Writing down what you said"}
      className="inline-flex h-11 items-center gap-3 rounded-full bg-accent pl-4 pr-1.5 text-sm font-semibold text-on-accent">
      {state === "listening" ? (
        <>
          <span aria-hidden className="h-2 w-2 animate-pulse rounded-full bg-danger" />
          <span>Listening</span>
          <span aria-hidden className="flex h-6 items-center gap-[3px]">
            {Array.from({ length: BARS }, (_, i) => (
              <span key={i} ref={(el) => { bars.current[i] = el; }}
                className="w-[3px] rounded-full bg-on-accent transition-[height] duration-75" style={{ height: 4 }} />))}
          </span>
          <span className="font-mono tabular">{secs}s</span>
          <button type="button" onClick={() => void finish()}
            className="h-8 cursor-pointer rounded-full bg-on-accent/15 px-4 text-xs font-semibold hover:bg-on-accent/25">Stop</button>
        </>
      ) : (
        <span className="pr-4">Writing down what you said…</span>
      )}
    </div>
  );
}
