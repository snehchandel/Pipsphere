/** Display names for the voices PIP can speak with: Kokoro's ("kokoro:bf_emma") and Piper's (file names). */
export const KOKORO_NAMES: Record<string, string> = {
  af_heart: "Heart (US)", af_bella: "Bella (US)", af_nicole: "Nicole (US)",
  bf_emma: "Emma (UK)", bf_isabella: "Isabella (UK)", am_michael: "Michael (US)", am_fenrir: "Fenrir (US)",
  bm_george: "George (UK)", bm_fable: "Fable (UK)",
};

export function voiceLabel(v: string): string {
  if (v.startsWith("kokoro:")) {
    const n = v.slice(7);
    return `Kokoro · ${KOKORO_NAMES[n] ?? n}`;
  }
  return `Piper · ${v}`;
}
