import { useEffect, useRef, useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router-dom";
import { api } from "../api/client";
import type { AskScope, ChatLine, Folder } from "../api/types";
import type { AskEngine } from "../components/AskPanel";
import { AskPanel } from "../components/AskPanel";
import { openChat, useChats } from "../lib/chats";
import { folderName } from "../lib/meetingFolder";

/* A conversation about the meetings, on its own page (/meetings/ask, /meetings/ask/<chat>): the first answer saves
   it as a chat under Recent (host chats.py, kind "meeting"), and opening it there shows only this conversation.
   A question typed on the Meetings page arrives in the navigation state and is asked once. A topic or person picked
   in the graph arrives in the address (?topic=... / ?person=... / ?series=...) and narrows every question; so does the
   folder open on the Meetings page (?folder=...), which the saved chat keeps. */

function scopeOf(search: string): { scope: AskScope; label: string } {
  const p = new URLSearchParams(search);
  const scope: AskScope = {};
  for (const k of ["topic", "person", "series", "folder"] as const) {
    const v = p.get(k);
    if (v) scope[k] = v;
  }
  const label = scope.topic ?? scope.person ?? scope.series ?? "";
  return { scope, label };
}

function Conversation({ id }: { id: string | null }) {
  const nav = useNavigate();
  const loc = useLocation();
  const { threads } = useChats();
  const { scope, label } = scopeOf(loc.search);
  const [folder, setFolder] = useState(scope.folder ?? "");
  const [folders, setFolders] = useState<Folder[]>([]);
  useEffect(() => { void api.folders().then((r) => setFolders(r.folders)).catch(() => undefined); }, []);
  const [title, setTitle] = useState(threads.find((t) => t.id === id)?.title
    ?? (label ? `Ask about ${label}` : "Ask your meetings"));
  // the first answer, handed over from the unsaved page when the chat got its id
  const [lines, setLines] = useState<ChatLine[]>(() => (loc.state as { lines?: ChatLine[] } | null)?.lines ?? []);
  const [pending, setPending] = useState<{ q: string; engine: AskEngine } | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const seen = useRef(false);  // the chat was listed under Recent once (so leaving the list means it was removed)
  const asked = useRef(false);

  useEffect(() => {
    if (!id) return;
    openChat(id);
    let alive = true;
    api.chat(id).then((c) => {
      if (!alive) return;
      setTitle(c.title);
      setFolder(c.folder ?? "");
      setLines((now) => (now.length > c.lines.length ? now : c.lines));
    }).catch(() => { if (alive) nav("/meetings", { replace: true }); });
    return () => { alive = false; };
  }, [id, nav]);
  useEffect(() => () => openChat(null), []);  // left the page: nothing stays "open" under Recent
  // removed under Recent while open: back to the meetings
  useEffect(() => {
    if (!id) return;
    if (threads.some((t) => t.id === id)) seen.current = true;
    else if (seen.current) nav("/meetings", { replace: true });
  }, [threads, id, nav]);

  const ask = async (q: string, engine: AskEngine) => {
    if (busy) return;
    setPending({ q, engine });
    setError("");
    setBusy(true);
    try {
      const r = await api.askMeetings(q, engine, id, scope);
      const answer: ChatLine = { who: "pip", text: r.answer, engine: r.engine, sources: r.sources, corrections: r.corrections,
        scope: r.scope };
      setLines((l) => [...l, { who: "you", text: q }, answer]);
      setPending(null);
      if (!id && r.chat_id) {
        setTitle(q);
        openChat(r.chat_id);
        nav(`/meetings/ask/${encodeURIComponent(r.chat_id)}${loc.search}`, { replace: true, state: { lines: [{ who: "you", text: q },
          answer] } });
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't answer that - try again.");
    } finally {
      setBusy(false);
    }
  };

  // a question asked from the Meetings page: asked once, on arrival
  const state = loc.state as { q?: string; engine?: AskEngine } | null;
  useEffect(() => {
    if (asked.current || !state?.q || id) return;
    asked.current = true;
    void ask(state.q, state.engine ?? "local");
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, on arrival
  }, []);

  return (
    <AskPanel title={title} folder={folder} only={folder ? folderName(folder, folders) || "a folder that is gone" : ""} lines={lines} pending={pending} error={error} busy={busy} onAsk={(q, e) => void ask(q, e)}
      onNew={() => { openChat(null); nav(`/meetings/ask${folder ? `?folder=${encodeURIComponent(folder)}` : ""}`); }} onBack={() => nav("/meetings")}
      onOpen={(mid, at) => nav(`/meetings?id=${encodeURIComponent(mid)}${at !== undefined ? `&at=${Math.floor(at)}` : ""}`)} />
  );
}

export default function MeetingChatView() {
  const { id } = useParams();
  const loc = useLocation();
  // one instance per chat (and per new conversation): opening another one starts clean
  return <Conversation key={id ?? `new:${loc.key}`} id={id ?? null} />;
}
