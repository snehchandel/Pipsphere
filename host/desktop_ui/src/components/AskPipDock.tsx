import { ExternalLink, X } from "lucide-react";
import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { openChat } from "../lib/chats";
import { AskChat } from "./AskChat";
import { AskDay } from "./AskDay";
import { PipMark } from "./PipMark";

/* Ask PIP on every page: a button at the bottom right (or "/") opens a chat panel. The first answer saves the chat
   under Recent in the sidebar, where it opens on its own page (/chat/<id>, day readouts too). On Today the panel is
   the day chat (AskDay: questions about the day + "Read your day"). Hidden on chat pages, which have their own field. */

export function AskPipDock() {
  const loc = useLocation();
  const nav = useNavigate();
  const [open, setOpen] = useState(false);
  const [round, setRound] = useState(0);   // "New chat" starts a clean conversation
  const [saved, setSaved] = useState<string | null>(null);
  const today = loc.pathname === "/";
  // a chat page has its own question field: no second "Ask PIP" over it
  const hidden = loc.pathname.startsWith("/chat/") || loc.pathname.startsWith("/meetings/ask");
  const shown = open;

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      const typing = !!t && (t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName));
      // a page with its own "/" search (Upcoming) handles the key first and marks it: then the dock stays shut
      if (e.key === "/" && !e.defaultPrevented && !typing && !e.ctrlKey && !e.metaKey && !e.altKey) { e.preventDefault(); setOpen(true); }
      else if (e.key === "Escape") { setOpen(false); openChat(null); }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);
  if (hidden) return null;
  return (
    <>
      {!shown && (
        <button type="button" onClick={() => setOpen(true)} aria-keyshortcuts="/"
          className="fixed bottom-6 right-6 z-40 flex h-14 cursor-pointer items-center gap-3 rounded-full bg-surface pl-2 pr-4 text-sm font-bold text-ink shadow-[var(--shadow-pop,0_8px_28px_rgba(0,0,0,0.16))] hover:bg-paper-2">
          <span className="grid h-10 w-10 place-items-center rounded-full bg-accent">
            <PipMark size={28} ink="var(--color-on-accent)" face="var(--color-accent)" /></span>
          Ask PIP<kbd className="rounded-[6px] bg-paper-2 px-1.5 font-mono text-xs text-muted">/</kbd></button>)}
      {shown && (
        <section role="dialog" aria-label="Ask PIP"
          className="fixed bottom-4 right-4 top-4 z-50 flex w-[min(400px,calc(100vw-2rem))] flex-col rounded-[var(--radius-card)] bg-surface p-5 shadow-[var(--shadow-pop,0_8px_28px_rgba(0,0,0,0.16))]">
          {today ? (
            <>
              <button type="button" aria-label="Close" onClick={() => { setOpen(false); openChat(null); }}
                className="absolute right-3 top-3 z-30 grid h-8 w-8 cursor-pointer place-items-center rounded-[10px] text-muted hover:bg-paper-2 hover:text-ink"><X size={16} aria-hidden /></button>
              <div className="pr-10"><AskDay /></div>
            </>
          ) : (<>
          <header className="mb-3 flex items-center gap-2">
            <h2 className="flex-1 text-lg font-bold text-ink">Ask PIP</h2>
            {saved && <button type="button" onClick={() => { setOpen(false); nav(`/chat/${encodeURIComponent(saved)}`); }}
              className="flex h-8 cursor-pointer items-center gap-1.5 rounded-[10px] px-2.5 text-xs font-semibold text-ink-2 hover:bg-paper-2">
              <ExternalLink size={13} aria-hidden />Open as page</button>}
            <button type="button" onClick={() => { setRound((r) => r + 1); setSaved(null); }}
              className="h-8 cursor-pointer rounded-[10px] border border-line-strong px-3 text-xs font-semibold text-ink-2 hover:bg-paper-2">New chat</button>
            <button type="button" aria-label="Close" onClick={() => { setOpen(false); openChat(null); }}
              className="grid h-8 w-8 cursor-pointer place-items-center rounded-[10px] text-muted hover:bg-paper-2 hover:text-ink"><X size={16} aria-hidden /></button>
          </header>
          <AskChat key={round} chatId={null} onSaved={(id) => setSaved(id)} />
          </>)}
        </section>)}
    </>
  );
}
