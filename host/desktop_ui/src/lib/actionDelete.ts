import { api } from "../api/client";
import type { ActionItem } from "../api/types";
import { deleteWithUndo } from "./toast";

/* Deleting an action item that isn't one (ADR-074): it goes at once with Undo, and a new summary doesn't bring it back.
   The key is the item's words, not its place: deleting one moves the others up. */

const key = (mid: string, a: ActionItem) => `action:${mid}:${a.task}`;

/** Items made into a task, reminder or parked note stay: what was made links back to the meeting through them. */
export const canDeleteAction = (a: ActionItem) => !(a.ref_id && ["task", "reminder", "parked"].includes(a.status ?? ""));
export const isDeleting = (pending: ReadonlySet<string>, mid: string, a: ActionItem) => pending.has(key(mid, a));
export const deleteAction = (mid: string, index: number, a: ActionItem) =>
  deleteWithUndo(key(mid, a), `“${a.task.length > 60 ? `${a.task.slice(0, 59)}…` : a.task}”`, () => api.deleteAction(mid, index, a.task));
