// Live store: canonical state from REST, refreshed by WebSocket events (reconnecting, no page reloads).
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { api } from "./client";
import type { DaySession, FullState, Health, PcRecording } from "./types";

export type Conn = "connecting" | "live" | "offline";
/** Latest meeting_updated event (n increments on every event so views can refetch). */
export interface MeetingEvt {
  n: number; id: string; status: string; progress?: number;
  summary_status?: string; summary_part?: number; summary_parts?: number;
}

interface LiveValue {
  state: FullState | null;
  health: Health | null;
  conn: Conn;
  fbVersion: number;
  meetingEvt: MeetingEvt;
  /** The PC recording's live status (elapsed time, levels: ~4 events a second while recording). */
  pcRec: PcRecording;
  /** Bumped when a phone or app starts/stops streaming a meeting. */
  streamsN: number;
  /** The spoken day summary as it runs (daily_summary_updated events); null until one starts. */
  daySession: DaySession | null;
  error: string | null;
  refresh: () => Promise<void>;
  run: <T>(fn: () => Promise<T>) => Promise<T | undefined>;
}

const LiveCtx = createContext<LiveValue | null>(null);

export function LiveProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<FullState | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const [conn, setConn] = useState<Conn>("connecting");
  const [fbVersion, setFbVersion] = useState(0);
  const [meetingEvt, setMeetingEvt] = useState<MeetingEvt>({ n: 0, id: "", status: "" });
  const [error, setError] = useState<string | null>(null);
  const [pcRec, setPcRec] = useState<PcRecording>({ active: false });
  const [streamsN, setStreamsN] = useState(0);
  const [daySession, setDaySession] = useState<DaySession | null>(null);
  const refreshTimer = useRef<number | null>(null);

  const refresh = useCallback(async () => {
    try {
      const [s, h] = await Promise.all([api.state(), api.health()]);
      setState(s);
      setHealth(h);
      setError(null);
    } catch {
      setConn("offline");
    }
  }, []);

  const scheduleRefresh = useCallback(() => {
    if (refreshTimer.current !== null) return;
    refreshTimer.current = window.setTimeout(() => {
      refreshTimer.current = null;
      void refresh();
    }, 60);
  }, [refresh]);

  useEffect(() => {
    let ws: WebSocket | null = null;
    let retry: number | undefined;
    let closed = false;
    const connect = () => {
      const proto = location.protocol === "https:" ? "wss" : "ws";
      ws = new WebSocket(`${proto}://${location.host}/ws/events`);
      ws.onopen = () => {
        setConn("live");
        void refresh();
      };
      ws.onmessage = (ev) => {
        const msg = JSON.parse(ev.data as string) as { event: string; data: Record<string, unknown> };
        if (msg.event === "timer_tick") {
          setState((s) => (s ? { ...s, timer: { ...s.timer, remaining_ms: Number(msg.data.remaining_ms),
            state: msg.data.state as FullState["timer"]["state"] } } : s));
          setFbVersion((v) => v + 1);
          return;
        }
        if (msg.event === "framebuffer_updated") return;
        if (msg.event === "recording_updated") {
          if (msg.data.stream) setStreamsN((n) => n + 1);
          else setPcRec(msg.data as unknown as PcRecording);
          return;
        }
        if (msg.event === "chats_updated") { // the chat list under Recent (lib/chats.ts reloads it)
          window.dispatchEvent(new Event("pip-chats"));
          return;
        }
        if (msg.event === "voice_updated") { // the optional voice was added or removed (lib/voicePack.ts)
          window.dispatchEvent(new Event("pip-voice"));
          return;
        }
        if (msg.event === "note_recording") { // a long note on PIP's mic (components/notes/PipRecorder.tsx)
          window.dispatchEvent(new CustomEvent("pip-note-recording", { detail: msg.data }));
          return;
        }
        if (msg.event === "daily_summary_updated") {
          setDaySession(msg.data as unknown as DaySession);
          return;
        }
        if (msg.event === "meeting_updated") { // recordings + transcription progress: the Meetings view refetches
          setMeetingEvt((m) => ({ n: m.n + 1, id: String(msg.data.id ?? ""), status: String(msg.data.status ?? ""),
            progress: typeof msg.data.progress === "number" ? msg.data.progress : undefined,
            summary_status: typeof msg.data.summary_status === "string" ? msg.data.summary_status : undefined,
            summary_part: typeof msg.data.summary_part === "number" ? msg.data.summary_part : undefined,
            summary_parts: typeof msg.data.summary_parts === "number" ? msg.data.summary_parts : undefined }));
          return;
        }
        scheduleRefresh();
        setFbVersion((v) => v + 1);
      };
      ws.onclose = () => {
        setConn("offline");
        if (!closed) retry = window.setTimeout(connect, 1500);
      };
      ws.onerror = () => ws?.close();
    };
    connect();
    const poll = window.setInterval(() => void api.health().then(setHealth).catch(() => setConn("offline")), 2000);
    return () => {
      closed = true;
      window.clearTimeout(retry);
      window.clearInterval(poll);
      ws?.close();
    };
  }, [refresh, scheduleRefresh]);

  const run = useCallback(async <T,>(fn: () => Promise<T>) => {
    try {
      const r = await fn();
      setError(null);
      scheduleRefresh();
      return r;
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      return undefined;
    }
  }, [scheduleRefresh]);

  useEffect(() => { void api.recording().then((r) => setPcRec(r.pc)).catch(() => undefined); }, []);

  const value = useMemo(() => ({ state, health, conn, fbVersion, meetingEvt, pcRec, streamsN, daySession, error,
    refresh, run }), [state, health, conn, fbVersion, meetingEvt, pcRec, streamsN, daySession, error, refresh, run]);
  return <LiveCtx.Provider value={value}>{children}</LiveCtx.Provider>;
}

export function useLive(): LiveValue {
  const v = useContext(LiveCtx);
  if (!v) throw new Error("useLive outside LiveProvider");
  return v;
}

export function fmtMs(ms: number): string {
  const s = Math.ceil(Math.max(0, ms) / 1000);
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
}

/** Has a PIP board ever been connected to this app? Until then the app hides everything about the board. */
export function usePip(): { known: boolean; linked: boolean } {
  const { health } = useLive();
  const linked = health?.link_state === "TETHERED";
  return { known: linked || !!health?.device_known, linked };
}
