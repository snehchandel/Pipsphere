/* Notes as Markdown pages (ADR-054, host/service/notes, /api/v1/notes): the page tree, search, [[links]], @mentions,
   tag suggestions and voice notes. Kept apart from client.ts so the notes feature stays in its own files. */
import { ApiError } from "./client";
import type { NoteBlock, NoteBrief, NoteHit, NoteItem, NoteMention, NotePage } from "./types";

const BASE = "/api/v1/notes";

async function req<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(BASE + path, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const j = await res.json();
      detail = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

export type NoteList = { folders: { id: string; name: string; color?: string | null }[]; notes: NoteBrief[]; recent: NoteBrief[] };
export type NotePatch = {
  title?: string; folder_id?: string | null; parent_id?: string | null; icon?: string; cover?: string;
  starred?: boolean; blocks?: Omit<NoteBlock, "position">[]; tag_hints?: string[];
};

/** A long voice note (GET /notes/record): idle, recording, transcribing, tidying, saved, empty, failed. `mic` is
    what a new one records on (the app's default microphone: PIP, or this PC's); `source` what this one records on. */
export type NoteRecording = {
  state: "idle" | "recording" | "transcribing" | "tidying" | "summarizing" | "saved" | "empty" | "failed";
  can_start: boolean; why: string; firmware?: string | null;
  mic?: { kind: "pip" | "pc" | "none"; id?: string; name: string }; pip_why?: string;
  /** "upload": an audio file uploaded in Notes (`name` = the file's name), made into a note with a summary */
  source?: "pip" | "pc" | "upload"; name?: string; engine_note?: string;
  started?: number; seconds?: number; progress?: number; note_id?: string; title?: string; error?: string;
  /** dictation: the page the words go into, and (once saved) the words added to it */
  into?: string | null; text?: string;
};

export type ItemKind = NoteItem["kind"];

export const notesApi = {
  /** A picture for an image block: the file's bytes go up as they are; the answer is where it is served. */
  uploadImage: async (file: Blob): Promise<{ name: string; src: string }> => {
    const res = await fetch(`${BASE}/images`, { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file });
    if (!res.ok) {
      let detail = res.statusText;
      try { detail = (await res.json()).detail; } catch { /* non-JSON */ }
      throw new ApiError(res.status, String(detail));
    }
    return (await res.json()) as { name: string; src: string };
  },
  /** What the page's item blocks show now; refs like "task:<id>". */
  items: (refs: string[]) => req<{ items: Record<string, NoteItem> }>("GET", `/items?refs=${encodeURIComponent(refs.join(","))}`),
  /** Make the task / subtask (a step of `parent`) / reminder / event a block stands for. */
  makeItem: (noteId: string, body: { kind: ItemKind; title: string; date?: string; time?: string; minutes?: number; parent?: string }) =>
    req<NoteItem>("POST", `/${noteId}/items`, body),
  changeItem: (kind: ItemKind, id: string, body: { title?: string; date?: string; time?: string; minutes?: number; done?: boolean }) =>
    req<NoteItem>("PATCH", `/items/${kind}/${id}`, body),
  list: () => req<NoteList>("GET", ""),
  get: (id: string) => req<NotePage>("GET", `/${id}`),
  create: (body: { title?: string; folder_id?: string | null; parent_id?: string | null; icon?: string }) =>
    req<NotePage>("POST", "", body),
  patch: (id: string, body: NotePatch) => req<NotePage>("PATCH", `/${id}`, body),
  remove: (id: string) => req<unknown>("DELETE", `/${id}`),
  viewed: (id: string) => req<unknown>("POST", `/${id}/viewed`),
  search: (q: string) => req<{ results: NoteHit[] }>("GET", `/search?q=${encodeURIComponent(q)}`),
  mentions: (q: string) => req<{ items: NoteMention[] }>("GET", `/mentions?q=${encodeURIComponent(q)}`),
  mentionTarget: (kind: string, id: string) => req<{ path: string }>("GET", `/mention/${kind}/${id}`),
  /** The page a [[link]] names; made (empty) when there is none yet. */
  resolve: (title: string, parent_id?: string | null) =>
    req<{ id: string; title: string; created: boolean }>("POST", "/resolve", { title, parent_id: parent_id ?? null }),
  tagSuggestions: (id: string) => req<{ suggestions: { name: string; why: string }[] }>("GET", `/${id}/tag-suggestions`),
  settings: () => req<{ voice_note_ai: "local" | "off"; local_ai?: { running: boolean; model_ready?: boolean } }>("GET", "/settings"),
  saveSettings: (voice_note_ai: "local" | "off") => req<{ voice_note_ai: string }>("PUT", "/settings", { voice_note_ai }),
  recording: () => req<NoteRecording>("GET", "/record"),
  /** `into` = a page id: dictation, the words are added to that page instead of making a new note */
  recordStart: (into?: string) => req<NoteRecording>("POST", `/record/start${into ? `?into=${encodeURIComponent(into)}` : ""}`),
  recordStop: () => req<NoteRecording>("POST", "/record/stop"),
  /** An audio file -> a note (transcribed, tidied, summarised on this PC); progress comes as note_recording events. */
  importAudio: async (file: File, folderId?: string | null): Promise<NoteRecording> => {
    const q = `filename=${encodeURIComponent(file.name)}${folderId ? `&folder_id=${encodeURIComponent(folderId)}` : ""}`;
    const res = await fetch(`${BASE}/import?${q}`, { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file });
    if (!res.ok) {
      let detail = res.statusText;
      try { detail = (await res.json()).detail; } catch { /* non-JSON */ }
      throw new ApiError(res.status, String(detail));
    }
    return (await res.json()) as NoteRecording;
  },
};
