"""Questions about today and what's coming up. The agenda is the source. Notes are extra context, not a planner."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

PROMPT = """You answer questions about the user's day using ONLY the agenda and notes below.
If they do not contain the answer, say so in one sentence. Never invent times or tasks.
Be brief: at most 6 sentences or a short list. Plain text, no markdown headings."""

TextLLM = Callable[[str, str], str]


def agenda_text(groups: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for group in groups:
        items = group.get("items") or []
        if not items:
            continue
        label = group.get("label") or group.get("date") or "Day"
        # the date beside the name, and an overdue item's own date, so the model never calls old work "today"
        lines.append(f"{label} ({group['date']})" if group.get("date") and group.get("label") else
                     "Overdue (left open on an earlier day, not today's)" if label == "Overdue" else label)
        for item in items[:12]:
            when = item.get("hhmm") or "anytime"
            was = f" (was due {item['date']})" if item.get("date") else ""
            lines.append(f"- {when} {item.get('title')}{was}")
    return "\n".join(lines) or "Nothing scheduled."


def ask(question: str, groups: list[dict[str, Any]], notes: list[dict[str, Any]], llm: TextLLM,
        earlier: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """`earlier` = the chat so far (chats.py lines), so a follow-up ("and tomorrow?") keeps its meaning."""
    note_lines = [f"- {n['title']}: {n.get('snippet') or ''}" for n in notes[:6]] or ["(no matching notes)"]
    talk = "".join(f"{'You' if ln.get('who') == 'you' else 'Pipsphere'}: {str(ln.get('text') or '')[:600]}\n"
                   for ln in earlier or [])
    before = f"Conversation so far:\n{talk}\n" if talk else ""
    answer = llm(PROMPT, f"{before}Question: {question}\n\nAgenda:\n{agenda_text(groups)}\n\nNotes:\n"
                 + "\n".join(note_lines))
    return {"answer": answer, "sources": [{"kind": "note", "id": n["id"], "title": n["title"]} for n in notes[:6]]}
