import { Plus, X } from "lucide-react";
import type { KeyboardEvent } from "react";
import { useRef } from "react";
import { cn } from "../../lib/utils";

/* A table in a note: a grid of one-line cells, the first row the header. Stored as a GitHub table in the page's
   Markdown. Enter goes down a row (a new one at the end), Tab moves along, the + buttons add a row or a column and
   the x on hover removes one. */
export function TableBlock({ id, rows, onChange }: { id: string; rows: string[][]; onChange: (rows: string[][]) => void }) {
  const box = useRef<HTMLDivElement>(null);
  const width = rows[0]?.length ?? 0;
  const focus = (r: number, c: number) => window.setTimeout(() =>
    box.current?.querySelector<HTMLInputElement>(`input[data-cell="${r}:${c}"]`)?.focus(), 0);
  const set = (r: number, c: number, v: string) => onChange(rows.map((row, ri) => (ri === r ? row.map((x, ci) => (ci === c ? v : x)) : row)));
  const addRow = (at = rows.length) => { onChange([...rows.slice(0, at), Array(width).fill(""), ...rows.slice(at)]); focus(at, 0); };
  const addCol = () => { onChange(rows.map((r) => [...r, ""])); focus(0, width); };
  const dropRow = (r: number) => rows.length > 1 && onChange(rows.filter((_, i) => i !== r));
  const dropCol = (c: number) => width > 1 && onChange(rows.map((r) => r.filter((_, i) => i !== c)));
  const key = (e: KeyboardEvent<HTMLInputElement>, r: number, c: number) => {
    if (e.key === "Enter") {
      e.preventDefault();
      if (r === rows.length - 1) addRow(); else focus(r + 1, c);
    } else if (e.key === "ArrowDown" && r < rows.length - 1) { e.preventDefault(); focus(r + 1, c); }
    else if (e.key === "ArrowUp" && r > 0) { e.preventDefault(); focus(r - 1, c); }
  };
  return (
    <div ref={box} className="group/table relative pb-7 pr-8">
      <div className="overflow-x-auto rounded-[12px] border border-line">
        <table aria-label="Table" className="w-full border-collapse text-base">
          <tbody>
            {rows.map((row, r) => (
              <tr key={r} className={cn("group/row", r === 0 ? "bg-paper-2/70 font-semibold text-ink" : "text-ink-2")}>
                {row.map((cell, c) => (
                  <td key={c} className={cn("relative min-w-28 border-line p-0", c < width - 1 && "border-r", r < rows.length - 1 && "border-b")}>
                    {r === 0 && width > 1 && (
                      <button type="button" aria-label={`Remove column ${c + 1}`} title="Remove this column" onClick={() => dropCol(c)}
                        className="absolute -top-3 left-1/2 z-10 hidden h-5 w-5 -translate-x-1/2 place-items-center rounded-full bg-surface text-muted
                          shadow-card ring-1 ring-line hover:text-danger group-hover/table:grid"><X size={11} aria-hidden /></button>)}
                    <input data-cell={`${r}:${c}`} {...(r === 0 && c === 0 ? { "data-edit": id } : {})} value={cell}
                      aria-label={r === 0 ? `Header ${c + 1}` : `Row ${r}, column ${c + 1}`}
                      placeholder={r === 0 ? `Column ${c + 1}` : ""} onChange={(e) => set(r, c, e.target.value)} onKeyDown={(e) => key(e, r, c)}
                      className="block w-full bg-transparent px-3 py-2 outline-none placeholder:font-normal placeholder:text-muted focus:bg-accent-soft/60" />
                  </td>))}
                <td className="w-0 p-0">
                  {rows.length > 1 && (
                    <button type="button" aria-label={`Remove row ${r + 1}`} title="Remove this row" onClick={() => dropRow(r)}
                      className="-mr-7 ml-1 hidden h-5 w-5 place-items-center rounded-full text-muted hover:bg-paper-2 hover:text-danger group-hover/row:grid">
                      <X size={11} aria-hidden /></button>)}
                </td>
              </tr>))}
          </tbody>
        </table>
      </div>
      <button type="button" onClick={() => addCol()} aria-label="Add a column" title="Add a column"
        className="absolute right-0 top-0 bottom-7 grid w-6 place-items-center rounded-[8px] text-muted opacity-0 transition-opacity hover:bg-paper-2
          hover:text-ink focus-visible:opacity-100 group-hover/table:opacity-100"><Plus size={14} aria-hidden /></button>
      <button type="button" onClick={() => addRow()} aria-label="Add a row" title="Add a row"
        className="absolute inset-x-0 bottom-0 mr-8 grid h-6 place-items-center rounded-[8px] text-muted opacity-0 transition-opacity hover:bg-paper-2
          hover:text-ink focus-visible:opacity-100 group-hover/table:opacity-100"><Plus size={14} aria-hidden /></button>
    </div>
  );
}
