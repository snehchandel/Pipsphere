import { useSyncExternalStore } from "react";
import { api } from "../api/client";
import type { ChatSummary, ChatThread } from "../api/types";

/* The chats under Recent: Ask PIP conversations and spoken day readouts, kept by the host (service/chats.py) so the
   PIP window, a browser on this PC and every restart show the same list. This module only mirrors that list and
   which chat is open; a "chats_updated" event (api/live.tsx -> "pip-chats") reloads it. */

export type { ChatLine, ChatSummary, ChatThread } from "../api/types";

const OLD_KEY = "pip-ask-threads";  // earlier versions kept chats in the window's own storage
const OLD_HIDDEN = "pip-ask-hidden";

const listeners = new Set<() => void>();
let threads: ChatSummary[] = [];
let openId: string | null = null;
let snap: { threads: ChatSummary[]; openId: string | null } = { threads, openId };
let started = false;

function emit() {
  snap = { threads, openId };
  listeners.forEach((l) => l());
}

export async function refreshChats() {
  try {
    threads = (await api.chats()).chats;
    emit();
  } catch { /* offline: keep what is shown */ }
}

/** Move the chats an earlier version kept in this window over to the host once, then forget the local copy. */
async function moveOldChats() {
  let old: ChatThread[] = [];
  let removed: string[] = [];
  try {
    const raw = JSON.parse(localStorage.getItem(OLD_KEY) || "[]") as ChatThread[];
    old = Array.isArray(raw) ? raw.filter((t) => t && typeof t.id === "string" && Array.isArray(t.lines)
      && (t.kind === "ask" || t.kind === "day")) : [];
    const gone = JSON.parse(localStorage.getItem(OLD_HIDDEN) || "[]") as string[];
    removed = Array.isArray(gone) ? gone.filter((id) => typeof id === "string") : [];
  } catch { /* unreadable: nothing to move */ }
  if (!old.length && !removed.length) return;
  try {
    await api.importChats(old.slice(0, 100), removed.slice(-200));
    localStorage.removeItem(OLD_KEY);
    localStorage.removeItem(OLD_HIDDEN);
  } catch { /* try again next start */ }
}

function start() {
  if (started) return;
  started = true;
  let soon = 0;  // several changes at once (an import) -> one reload
  window.addEventListener("pip-chats", () => {
    window.clearTimeout(soon);
    soon = window.setTimeout(() => void refreshChats(), 150);
  });
  void moveOldChats().finally(() => void refreshChats());
}

export function openChat(id: string | null) {
  openId = id;
  emit();
}

export async function deleteChat(id: string) {
  threads = threads.filter((t) => t.id !== id);
  if (openId === id) openId = null;
  emit();
  try { await api.deleteChat(id); } finally { void refreshChats(); }
}

function subscribe(l: () => void) {
  start();
  listeners.add(l);
  return () => listeners.delete(l);
}

export function useChats() {
  return useSyncExternalStore(subscribe, () => snap, () => snap);
}
