import type { MentionList } from "../api/types";

/* @mentions in the Ask box (ADR-067): "@" opens a list of the people and meetings a question may name; typing after
   it narrows the list. The pick goes into the question as text ("@Sam", "@Weekly sync (2026-11-24)", "@Weekly sync"
   for the whole series), which the host matches exactly - so a mention also works in follow-ups and saved chats. */

export type MentionKind = "person" | "series" | "meeting";

export interface MentionItem {
  key: string;
  kind: MentionKind;
  label: string;   // shown in the list
  hint: string;    // shown on the right: "4 meetings", "all 6", "Nov 24"
  insert: string;  // put into the question, "@" included
  find: string;    // what typing matches (label + hint), lower case
}

/** The "@query" the caret is in, if any: an "@" at the start or after a space or bracket, no line break after it. */
export function mentionAt(text: string, caret: number): { start: number; query: string } | null {
  const before = text.slice(0, caret);
  const at = before.lastIndexOf("@");
  if (at < 0 || (at > 0 && !/[\s([{"']/.test(before[at - 1]))) return null;
  const query = before.slice(at + 1);
  if (query.length > 60 || /[\n@]/.test(query) || /\s{2}$/.test(query)) return null;
  return { start: at, query };
}

export function shortDate(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  if (!y || !m || !d) return iso;
  const date = new Date(y, m - 1, d);
  const sameYear = y === new Date().getFullYear();
  return date.toLocaleDateString([], { month: "short", day: "numeric", ...(sameYear ? {} : { year: "numeric" }) });
}

export function mentionItems(list: MentionList): MentionItem[] {
  const out: MentionItem[] = [];
  for (const p of list.people) {
    const hint = `${p.meetings} meeting${p.meetings === 1 ? "" : "s"}`;
    out.push({ key: `p:${p.name}`, kind: "person", label: p.name, hint, insert: `@${p.name}`, find: p.name.toLowerCase() });
  }
  for (const s of list.series) {
    const hint = `all ${s.meetings}`;
    out.push({ key: `s:${s.title}`, kind: "series", label: s.title, hint, insert: `@${s.title}`,
      find: `${s.title} all series`.toLowerCase() });
  }
  for (const m of list.meetings) {
    const hint = shortDate(m.date);
    out.push({ key: `m:${m.id}`, kind: "meeting", label: m.title, hint, insert: `@${m.label}`,
      find: `${m.title} ${hint} ${m.date}`.toLowerCase() });
  }
  return out;
}

const LIMITS: Record<MentionKind, number> = { person: 4, series: 3, meeting: 6 };

/** The items the query names: every typed word starts a word of the item (in any order), names that start with
 *  the query first; then people, series, meetings (newest first, as listed), a few of each. */
export function filterMentions(items: MentionItem[], query: string): MentionItem[] {
  const q = query.trim().toLowerCase();
  const typed = q.split(/\s+/).filter(Boolean);
  const hits = items.filter((it) => {
    const words = it.find.split(/[\s\-–—,.:;/()&]+/).filter(Boolean);
    return typed.every((t) => words.some((w) => w.startsWith(t)) || (t.length > 2 && it.find.includes(t)));
  });
  const order: MentionKind[] = ["person", "series", "meeting"];
  const out: MentionItem[] = [];
  for (const kind of order) {
    const mine = hits.filter((h) => h.kind === kind);
    mine.sort((a, b) => Number(!a.label.toLowerCase().startsWith(q)) - Number(!b.label.toLowerCase().startsWith(q)));
    out.push(...mine.slice(0, LIMITS[kind]));
  }
  return out;
}
