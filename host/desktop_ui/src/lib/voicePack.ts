import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type { VoicePack } from "../api/types";

/* The optional voice (ADR-080), wherever it is offered: every copy on screen follows the same download. */
export function useVoicePack() {
  const [v, setV] = useState<VoicePack | null>(null);
  const load = useCallback(() => void api.voicePack().then(setV).catch(() => undefined), []);
  useEffect(() => {
    load();
    window.addEventListener("pip-voice", load);
    return () => window.removeEventListener("pip-voice", load);
  }, [load]);
  const busy = v?.state === "downloading" || v?.state === "unpacking";
  useEffect(() => {
    if (!busy) return;
    const t = window.setInterval(load, 1000);
    return () => window.clearInterval(t);
  }, [busy, load]);
  return { v, busy, changed: () => window.dispatchEvent(new Event("pip-voice")) };
}
