import { useSyncExternalStore } from "react";

/* Toasts (DESIGN v3 §7): one line, bottom-right, at most three stacked. Information stays 3.5 s, an Undo 6.5 s; the
   timer pauses while the pointer or focus is on the toast. Nothing takes focus. */

export interface ToastAction { label: string; run: () => void }
export interface Toast { id: number; text: string; tone: "info" | "ok" | "danger"; action?: ToastAction; ms: number }

let seq = 0;
let list: Toast[] = [];
const subs = new Set<() => void>();
const emit = () => { list = [...list]; subs.forEach((f) => f()); };

export function toast(text: string, opts: { tone?: Toast["tone"]; action?: ToastAction; ms?: number } = {}): number {
  const id = ++seq;
  list = [...list, { id, text, tone: opts.tone ?? "info", action: opts.action, ms: opts.ms ?? (opts.action ? 6500 : 3500) }].slice(-3);
  emit();
  return id;
}

export function dismissToast(id: number) {
  list = list.filter((t) => t.id !== id);
  emit();
}

export function useToasts(): Toast[] {
  return useSyncExternalStore((f) => { subs.add(f); return () => subs.delete(f); }, () => list);
}

/* Deleting without a dialog (DESIGN v3 §3.1, §7): the item leaves every list at once, an Undo toast stands for 6.5 s,
   and only then is the host asked to delete it. Undo (or Ctrl+Z) brings it back exactly, since it never left the
   host. Closing the window commits whatever is waiting. */

const pending = new Map<string, { commit: () => Promise<unknown>; toast: number; timer: number }>();
const psubs = new Set<() => void>();
let pendingIds: ReadonlySet<string> = new Set();
const pemit = () => { pendingIds = new Set(pending.keys()); psubs.forEach((f) => f()); };
const undoStack: string[] = [];

function commit(key: string) {
  const p = pending.get(key);
  if (!p) return;
  window.clearTimeout(p.timer);
  pending.delete(key);
  pemit();
  p.commit().catch(() => {
    toast("That could not be deleted. It is back in the list.", { tone: "danger" });
  });
}

export function undoDelete(key?: string) {
  const k = key ?? undoStack.pop();
  if (!k) return;
  const p = pending.get(k);
  if (!p) return;
  window.clearTimeout(p.timer);
  dismissToast(p.toast);
  pending.delete(k);
  pemit();
}

/** Remove an item at once with an Undo. `key` is unique for the item ("task:<id>"); `commit` does the real delete. */
export function deleteWithUndo(key: string, what: string, doDelete: () => Promise<unknown>) {
  if (pending.has(key)) return;
  const id = toast(what.startsWith("Deleted") ? what : `Deleted ${what}`, { action: { label: "Undo", run: () => undoDelete(key) }, ms: 6500 });
  const timer = window.setTimeout(() => { dismissToast(id); commit(key); }, 6500);
  pending.set(key, { commit: doDelete, toast: id, timer });
  undoStack.push(key);
  pemit();
}

/** The keys of items deleted but still undoable: lists leave them out. */
export function usePendingDeletes(): ReadonlySet<string> {
  return useSyncExternalStore((f) => { psubs.add(f); return () => psubs.delete(f); }, () => pendingIds);
}

if (typeof window !== "undefined") {
  window.addEventListener("pagehide", () => { for (const k of [...pending.keys()]) commit(k); });
  window.addEventListener("keydown", (e) => {
    const t = e.target as HTMLElement | null;
    const typing = !!t && (t.isContentEditable || ["INPUT", "TEXTAREA"].includes(t.tagName));
    if (!typing && (e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === "z" && undoStack.some((k) => pending.has(k))) {
      e.preventDefault();
      while (undoStack.length && !pending.has(undoStack[undoStack.length - 1])) undoStack.pop();
      undoDelete();
    }
  });
}
