import { useEffect, useRef, useState } from "react";
import { MOD } from "../lib/platform";

/* Right-click anywhere in the app (ADR-068): the app window turns the browser's own menu off, so text fields and
   selected text get this one - Cut, Copy, Paste, Select all in a field; Copy for selected text elsewhere (a
   transcript line, a summary, an answer). A part of the app with its own menu (the notes editor) handles the click
   first and this one stays away. Paste types the text in through the browser's own editing, so the page sees it as
   typed (React state, the @ list, Ctrl+Z all follow). */

type Editable = HTMLInputElement | HTMLTextAreaElement;
type Menu = { x: number; y: number; field: Editable | null; selected: string };

const TEXT_INPUTS = new Set(["text", "search", "email", "url", "tel", "password", "number", ""]);

/* In PIP's own window the clipboard goes through the app (service/clipboard.py): WebView2 would ask for a permission
   it never gets. In a plain browser (development) the browser clipboard is used. */
type Bridge = { clipboard_text?: () => Promise<string>; clipboard_set?: (t: string) => Promise<boolean> };
const bridge = (): Bridge | undefined => (window as unknown as { pywebview?: { api?: Bridge } }).pywebview?.api;

async function readClipboard(): Promise<string> {
  const b = bridge();
  if (b?.clipboard_text) return await b.clipboard_text();
  return await navigator.clipboard.readText();
}

async function writeClipboard(text: string): Promise<void> {
  const b = bridge();
  if (b?.clipboard_set && (await b.clipboard_set(text))) return;
  await navigator.clipboard.writeText(text);
}

function editableOf(t: EventTarget | null): Editable | null {
  if (t instanceof HTMLTextAreaElement) return t.readOnly || t.disabled ? null : t;
  if (t instanceof HTMLInputElement && TEXT_INPUTS.has(t.type)) return t.readOnly || t.disabled ? null : t;
  return null;
}

function fieldSelection(f: Editable): string {
  try {
    return f.value.slice(f.selectionStart ?? 0, f.selectionEnd ?? 0);
  } catch {  // type=number has no selection
    return "";
  }
}

export function TextMenu() {
  const [menu, setMenu] = useState<Menu | null>(null);
  const [note, setNote] = useState("");
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const open = (e: MouseEvent) => {
      if (e.defaultPrevented) return;  // a menu of its own (the notes editor)
      const field = editableOf(e.target);
      const selected = field ? fieldSelection(field) : window.getSelection()?.toString() ?? "";
      if (!field && !selected.trim()) return;
      e.preventDefault();
      field?.focus();
      setNote("");
      setMenu({ x: e.clientX, y: e.clientY, field, selected });
    };
    const close = () => setMenu(null);
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") close(); };
    document.addEventListener("contextmenu", open);
    window.addEventListener("blur", close);
    window.addEventListener("resize", close);
    document.addEventListener("scroll", close, true);
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("contextmenu", open);
      window.removeEventListener("blur", close);
      window.removeEventListener("resize", close);
      document.removeEventListener("scroll", close, true);
      document.removeEventListener("keydown", key);
    };
  }, []);
  useEffect(() => {
    if (!menu) return;
    const away = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setMenu(null); };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, [menu]);
  useEffect(() => {
    if (!note) return;
    const t = window.setTimeout(() => setNote(""), 3500);
    return () => window.clearTimeout(t);
  }, [note]);

  const act = async (what: "cut" | "copy" | "paste" | "all") => {
    const m = menu;
    setMenu(null);
    if (!m) return;
    const f = m.field;
    try {
      if (what === "all") {
        f?.focus();
        f?.select();
        return;
      }
      if (what === "paste") {
        const text = await readClipboard();
        if (!f || !text) return;
        f.focus();
        if (!document.execCommand("insertText", false, text)) f.setRangeText(text, f.selectionStart ?? f.value.length, f.selectionEnd ?? f.value.length, "end");
        return;
      }
      if (m.selected) await writeClipboard(m.field ? m.selected : m.selected.replace(/\s+$/, ""));
      if (what === "cut" && f) {
        f.focus();
        document.execCommand("delete");
      }
    } catch {
      setNote(`The clipboard is blocked here. Use ${MOD}+C / ${MOD}+V.`);
    }
  };

  const items: { k: "cut" | "copy" | "paste" | "all"; label: string; hint: string; on: boolean }[] = menu?.field
    ? [{ k: "cut", label: "Cut", hint: `${MOD}+X`, on: !!menu.selected }, { k: "copy", label: "Copy", hint: `${MOD}+C`, on: !!menu.selected },
      { k: "paste", label: "Paste", hint: `${MOD}+V`, on: true }, { k: "all", label: "Select all", hint: `${MOD}+A`, on: !!menu.field.value }]
    : [{ k: "copy", label: "Copy", hint: `${MOD}+C`, on: true }];
  const w = 176, h = items.length * 30 + 8;
  return (
    <>
      {menu && (
        <div ref={box} role="menu" aria-label="Edit" onMouseDown={(e) => e.preventDefault()}
          style={{ left: Math.min(menu.x, window.innerWidth - w - 4), top: Math.min(menu.y, window.innerHeight - h - 4), width: w }}
          className="fixed z-[60] rounded-control bg-surface p-1 shadow-[var(--shadow-pop,0_8px_28px_rgba(0,0,0,0.16))]">
          {items.map((it) => (
            <button key={it.k} type="button" role="menuitem" disabled={!it.on} onClick={() => void act(it.k)}
              className="flex w-full items-center justify-between rounded-control px-2.5 py-1.5 text-left text-xs text-ink hover:bg-paper-2 disabled:opacity-40 disabled:hover:bg-transparent">
              {it.label}<span className="text-xs text-muted">{it.hint}</span></button>))}
        </div>)}
      {note && <p role="status" className="fixed bottom-4 left-1/2 z-[60] -translate-x-1/2 rounded-control bg-surface px-3 py-2 text-xs text-ink shadow-[var(--shadow-pop,0_8px_28px_rgba(0,0,0,0.16))]">{note}</p>}
    </>
  );
}
