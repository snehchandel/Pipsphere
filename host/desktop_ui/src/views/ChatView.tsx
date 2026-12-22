import { MessagesSquare } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api } from "../api/client";
import type { ChatThread } from "../api/types";
import { AskChat } from "../components/AskChat";
import { openChat, useChats } from "../lib/chats";

/* A kept chat on its own page (/chat/<id>), opened from Recent in the sidebar: an Ask PIP conversation or a spoken day
   readout (kind "day"). Questions continue it (the readout is the context of the first one). */

export default function ChatView() {
  const { id = "" } = useParams();
  const nav = useNavigate();
  const { threads } = useChats();
  const [chat, setChat] = useState<ChatThread | null>(null);
  const seen = useRef(false);
  useEffect(() => {
    let alive = true;
    openChat(id);
    api.chat(id).then((c) => { if (alive) setChat(c); }).catch(() => { if (alive) nav("/", { replace: true }); });
    return () => { alive = false; };
  }, [id, nav]);
  useEffect(() => () => openChat(null), []);  // left the page: nothing stays "open" (Today's panel would show it)
  // deleted under Recent while open: back to Today
  useEffect(() => {
    if (threads.some((t) => t.id === id)) seen.current = true;
    else if (seen.current) nav("/", { replace: true });
  }, [threads, id, nav]);
  if (!chat || chat.id !== id) return <p className="py-16 text-center text-sm text-muted">Opening the chat…</p>;
  return (
    <section aria-label={chat.title} className="mx-auto flex h-[calc(100vh-48px)] min-h-[420px] max-w-[760px] flex-col">
      <header className="mb-3 flex items-center gap-2 border-b border-line pb-3">
        <MessagesSquare size={20} aria-hidden className="shrink-0 text-muted" />
        <div className="min-w-0">
          <h1 className="page-title truncate" title={chat.title}>{chat.title}</h1>
          <p className="text-xs text-muted">{chat.kind === "day" ? "Your day, as Pipsphere read it" : "Ask Pipsphere"} · kept under Recent · questions continue it</p>
        </div>
      </header>
      <AskChat key={chat.id} chatId={chat.id} initial={chat.lines} big />
    </section>
  );
}
