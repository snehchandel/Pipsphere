import { ExternalLink, X } from "lucide-react";
import { useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { AskChat } from "./AskChat";
import { AskDay } from "./AskDay";
import { IconButton } from "./ui/controls";
import { Button } from "./ui/button";

/* Ask PIP (DESIGN v3 §5.3): a right-hand panel, collapsed by default, opened from the top bar, "/" or Ctrl+\. It
   pushes the page aside instead of covering it. The first answer saves the chat under Pinned and recent, where it
   opens on its own page (/chat/<id>). On Today the panel is the day chat (AskDay: questions about the day + "Read
   your day"). */

export function AskPipPanel({ onClose }: { onClose: () => void }) {
  const loc = useLocation();
  const nav = useNavigate();
  const [round, setRound] = useState(0);
  const [saved, setSaved] = useState<string | null>(null);
  const today = loc.pathname === "/";
  return (
    <section role="dialog" aria-label="Ask Pipsphere" aria-modal="false"
      className="flex w-[380px] shrink-0 flex-col border-l border-line bg-surface">
      <header className="flex h-10 shrink-0 items-center gap-1 border-b border-line px-3">
        <h2 className="panel-title flex-1">Ask Pipsphere</h2>
        {!today && saved && <Button size="sm" variant="ghost" onClick={() => { onClose(); nav(`/chat/${encodeURIComponent(saved)}`); }}>
          <ExternalLink size={15} aria-hidden />Open as page</Button>}
        {!today && <Button size="sm" variant="ghost" onClick={() => { setRound((r) => r + 1); setSaved(null); }}>New chat</Button>}
        <IconButton label="Close" shortcut="Esc" onClick={onClose}><X size={18} aria-hidden /></IconButton>
      </header>
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto p-3"
        onKeyDown={(e) => { if (e.key === "Escape") onClose(); }}>
        {today ? <AskDay /> : <AskChat key={round} chatId={null} onSaved={(id) => setSaved(id)} />}
      </div>
    </section>
  );
}
