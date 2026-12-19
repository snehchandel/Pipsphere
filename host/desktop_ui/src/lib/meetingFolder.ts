import { useSyncExternalStore } from "react";
import type { Folder, MeetingListItem } from "../api/types";

/* The folder open on the Meetings page (ADR-076): the list, Find, Ask, "@" and the graph keep to it, and new
   recordings made there go into it. "" = all meetings, "none" = the ones in no folder; remembered on this PC. */

const KEY = "pip.meetings.folder";
export const NO_FOLDER = "none";
const subs = new Set<() => void>();

export function setMeetingFolder(id: string) {
  localStorage.setItem(KEY, id);
  subs.forEach((f) => f());
}

export function useMeetingFolder(): string {
  return useSyncExternalStore((f) => { subs.add(f); return () => { subs.delete(f); }; }, () => localStorage.getItem(KEY) ?? "");
}

export function inMeetingFolder(m: MeetingListItem, folder: string): boolean {
  return !folder || (folder === NO_FOLDER ? !m.folder_id : m.folder_id === folder);
}

/** "Work", "No folder", or "" for all meetings (and for a folder that is gone). */
export function folderName(folder: string | null | undefined, folders: Pick<Folder, "id" | "name">[]): string {
  return !folder ? "" : folder === NO_FOLDER ? "No folder" : folders.find((f) => f.id === folder)?.name ?? "";
}
