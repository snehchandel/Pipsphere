import { useEffect, useSyncExternalStore } from "react";
import { api } from "../api/client";
import { useLive } from "../api/live";

/* Which items came from which meeting (GET /meetings/sources, ADR-071). One shared copy for the whole app: every row
   on every tab asks it by item id and shows a clickable pill naming the meeting (MeetingPill). */

export type MeetingSource = { meeting_id: string; title: string; kind: string };
let map: Record<string, MeetingSource> = {};
let at = 0;
let busy = false;
const subs = new Set<() => void>();

function refresh(force = false) {
  if (busy || (!force && Date.now() - at < 4000)) return;
  busy = true;
  api.meetingSources().then((r) => { map = r.items; at = Date.now(); subs.forEach((f) => f()); })
    .catch(() => undefined).finally(() => { busy = false; });
}

/** The meeting an item came from, or null. Reloads when a meeting changes or the item lists change. */
export function useMeetingSources(): Record<string, MeetingSource> {
  const { state, meetingEvt } = useLive();
  const rev = state?.revision;
  useEffect(() => { refresh(); }, [rev]);
  useEffect(() => { refresh(true); }, [meetingEvt.n]);
  return useSyncExternalStore((f) => { subs.add(f); return () => { subs.delete(f); }; }, () => map);
}

export const meetingLink = (id: string) => `/meetings?id=${encodeURIComponent(id)}`;
