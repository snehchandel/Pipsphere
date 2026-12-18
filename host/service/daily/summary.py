"""The day summary: what happened today, what tomorrow holds, and today's meeting action items - as plain facts
(for the app), as a short spoken script (for PIP or the PC's speakers) and as questions about each action item.

Everything here is deterministic and local: no AI writes the script, so nothing is invented and it is ready at
once. Spoken answers are understood with the same date rules as the rest of PIP (calendar/timeparse.py):
"Friday at 10" / "tomorrow" / "yes" (its own due date) -> a reminder; "make it a task" -> a task; "park it";
"not mine" -> dismissed; "skip" -> left undecided (it stays on the calendar as "from meeting"); "stop" -> done."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from ..calendar.agenda import day_items
from ..calendar.timeparse import parse_when
from ..meetings.actions import meeting_day

MAX_QUESTIONS = 12  # more than this in one evening is a chore; the rest wait in the app
DEFAULT_HHMM = "09:00"


def spoken_time(hhmm: str) -> str:
    h, m = int(hhmm[:2]), int(hhmm[3:5])
    ap = "a.m." if h < 12 else "p.m."
    return f"{(h - 1) % 12 + 1}{f':{m:02d}' if m else ''} {ap}"


def spoken_day(d: date, today: date) -> str:
    if d == today:
        return "today"
    if d == today + timedelta(days=1):
        return "tomorrow"
    if 0 < (d - today).days < 7:
        return d.strftime("%A")
    return f"{d.strftime('%A, %B')} {d.day}"


def dot(text: str) -> str:
    """End a sentence once ("... 10 a.m." stays, no "a.m..")."""
    return text if text.endswith((".", "!", "?")) else text + "."


def _join(names: list[str]) -> str:
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _clean(text: str, n: int = 90) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip().rstrip(".")
    return text if len(text) <= n else text[: n - 1].rsplit(" ", 1)[0] + "..."


def find_item(items: list[dict[str, Any]], q: dict[str, Any]) -> int | None:
    """Where a question's action item is now: deleting one in the app meanwhile moves the others up."""
    at = [i for i, a in enumerate(items) if _clean(a.get("task"), 160) == q["task"]]
    return q["index"] if q["index"] in at else at[0] if at else None


def _first_sentence(text: str) -> str:
    text = re.sub(r"\[\d{1,2}:\d{2}(?::\d{2})?\]\s*", "", str(text or "")).strip()
    m = re.match(r"(.+?[.!?])(\s|$)", text)
    return _clean(m.group(1) if m else text, 160)


# ---- facts -----------------------------------------------------------------------------------------------------
def gather(manager: Any, meetings: list[dict[str, Any]], now: datetime) -> dict[str, Any]:
    """Today's and tomorrow's facts. `meetings` = MeetingStore.all_with_summaries() (summaries parsed)."""
    tz: ZoneInfo = manager.tz
    local = now.astimezone(tz)
    today, tomorrow = local.date(), local.date() + timedelta(days=1)
    tasks = manager.tasks.list_tasks(today.isoformat(), tomorrow.isoformat(), include_done=True)
    reminders = manager.tasks.reminders(include_done=True)
    alarms = manager.alarms.list()
    todays = [t for t in tasks if t["target_date"] == today.isoformat()]
    done = [t for t in todays if t["status"] == "COMPLETED"]
    open_ = [t for t in todays if t["status"] != "COMPLETED"]
    steps_done = sum(1 for t in todays for s in t.get("steps") or [] if s["status"] == "COMPLETED")
    rem_today = [i for i in day_items([], reminders, [], today, tz) if i["kind"] == 1]
    parked_today = [p for p in manager.tasks.parked()
                    if _utc_day(p.get("created_at"), tz) == today]

    met, questions = [], []
    tomorrow_from_meetings = []
    for m in meetings:
        if m.get("archived") or not m.get("summary"):
            continue
        s = m["summary"]
        items = s.get("action_items") or []
        if meeting_day(m) == today:
            met.append({"id": m["id"], "title": m.get("title") or s.get("title") or "Meeting",
                        "outcome": _first_sentence(s.get("outcome") or s.get("summary") or ""),
                        "decisions": len(s.get("decisions") or []), "actions": len(items)})
            for i, a in enumerate(items):
                if a.get("status", "new") != "new" or a.get("done"):
                    continue
                questions.append({"meeting_id": m["id"], "meeting": m.get("title") or "Meeting", "index": i,
                                  "task": _clean(a.get("task"), 160), "owner": a.get("owner") or "",
                                  "mine": bool(a.get("mine")), "due": a.get("due") or "",
                                  "due_date": a.get("due_date"), "due_time": a.get("due_time")})
        for i, a in enumerate(items):  # undecided items of ANY meeting that fall due tomorrow
            if (a.get("status", "new") == "new" and not a.get("done") and a.get("due_date") == tomorrow.isoformat()
                    and (a.get("mine") or not a.get("owner"))):
                tomorrow_from_meetings.append({"title": _clean(a.get("task")), "hhmm": a.get("due_time") or "",
                                               "kind": 3, "meeting": m.get("title") or "Meeting",
                                               "meeting_id": m["id"], "index": i})
    # the user's own (and unowned) items first, other people's after
    questions.sort(key=lambda q: (not q["mine"] and bool(q["owner"]), q["meeting"], q["index"]))
    nxt = [i for i in day_items(tasks, reminders, alarms, tomorrow, tz) if not i["done"]]
    nxt += [i for i in tomorrow_from_meetings
            if not any(q["meeting_id"] == i["meeting_id"] and q["index"] == i["index"] for q in questions)]
    nxt.sort(key=lambda i: (i["hhmm"] or "99:99", i["kind"]))
    return {
        "date": today.isoformat(), "weekday": today.strftime("%A"),
        "today": {"done": [_brief(t) for t in done], "open": [_brief(t) for t in open_], "steps_done": steps_done,
                  "reminders": [{"title": r["title"], "hhmm": r["hhmm"], "done": r["done"]} for r in rem_today],
                  "parked": [p["title"] for p in parked_today]},
        "meetings": met,
        "tomorrow": {"date": tomorrow.isoformat(), "weekday": tomorrow.strftime("%A"),
                     "items": [{"title": i["title"], "hhmm": i["hhmm"], "kind": i["kind"],
                                "recurring": bool(i.get("recurring")), "meeting": i.get("meeting")} for i in nxt]},
        "questions": questions,
    }


def _brief(t: dict[str, Any]) -> dict[str, Any]:
    return {"id": t["id"], "title": t.get("short_title") or t["title"], "hhmm": t.get("start_hhmm") or ""}


def _utc_day(iso: str | None, tz: ZoneInfo) -> date | None:
    if not iso:
        return None
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).astimezone(tz).date()
    except ValueError:
        return None


# ---- the spoken script -----------------------------------------------------------------------------------------
def script(facts: dict[str, Any], ask: bool = True) -> list[str]:
    """Short paragraphs, each spoken as one piece (so Stop is quick and the app can follow along)."""
    t, parts = facts["today"], []
    done, open_ = t["done"], t["open"]
    names = lambda xs: _join([_clean(x["title"], 60) for x in xs[:3]]) + (  # noqa: E731
        f", and {len(xs) - 3} more" if len(xs) > 3 else "")
    if done or open_:
        if done and not open_:
            day = f"You finished everything you planned today: {names(done)}. Well done."
        elif done:
            day = f"You finished {len(done)} of {len(done) + len(open_)} tasks: {names(done)}. Still open: {names(open_)}."
        else:
            day = f"Today's {_plural(len(open_), 'task')} {'is' if len(open_) == 1 else 'are'} still open: {names(open_)}."
        if t["steps_done"]:
            day += f" You ticked off {_plural(t['steps_done'], 'step')} along the way."
    else:
        day = "Nothing was planned on PIP for today."
    parts.append(f"Here's your day, {facts['weekday']}. {day}")
    rem_open = [r for r in t["reminders"] if not r["done"]]
    extra = []
    if rem_open:
        extra.append(f"{_plural(len(rem_open), 'reminder')} from today {'is' if len(rem_open) == 1 else 'are'} still open: "
                     + _join([_clean(r["title"], 60) for r in rem_open[:3]]) + ".")
    if t["parked"]:
        extra.append(f"You parked {_plural(len(t['parked']), 'idea')} for later.")
    if extra:
        parts.append(" ".join(extra))
    for m in facts["meetings"][:4]:
        line = f"Meeting: {_clean(m['title'], 70)}."
        if m["outcome"]:
            line += f" {m['outcome']}."
        if m["actions"]:
            line += f" It left {_plural(m['actions'], 'action item')}."
        parts.append(line.replace("..", "."))
    if len(facts["meetings"]) > 4:
        parts.append(f"And {len(facts['meetings']) - 4} more meetings; they're in the app.")
    parts.append(tomorrow_line(facts))
    qs = facts["questions"]
    if qs and ask:
        n = min(len(qs), MAX_QUESTIONS)
        parts.append(f"Today's meetings left {_plural(len(qs), 'action item')} with no reminder yet. "
                     f"I'll read {'it' if n == 1 else 'them'} one by one. For each, say a day like "
                     "'Friday at 10', 'yes' for its own date, 'task', 'not mine', or 'skip'.")
    elif qs:
        parts.append(f"Today's meetings left {_plural(len(qs), 'action item')}: "
                     + "; ".join(q["task"] for q in qs[:5]) + ".")
    return parts


def tomorrow_line(facts: dict[str, Any]) -> str:
    tm = facts["tomorrow"]
    items = tm["items"]
    if not items:
        return f"Tomorrow, {tm['weekday']}, is clear so far."
    said = []
    for i in items[:5]:
        what = _clean(i["title"], 60)
        kind = {1: "reminder: ", 2: "alarm: ", 3: "from a meeting: "}.get(i["kind"], "")
        said.append(f"at {spoken_time(i['hhmm'])}, {kind}{what}" if i["hhmm"] else f"{kind}{what}")
    more = f", and {len(items) - 5} more" if len(items) > 5 else ""
    return dot(f"Coming up tomorrow, {tm['weekday']}: " + "; ".join(said) + more)


def question(q: dict[str, Any], today: date, n: int, total: int) -> str:
    who = "" if q["mine"] or not q["owner"] else f" That one is {q['owner']}'s."
    due = ""
    if q.get("due_date"):
        d = date.fromisoformat(q["due_date"])
        due = " " + dot(f"Due {spoken_day(d, today)}" + (f" at {spoken_time(q['due_time'])}" if q.get("due_time") else ""))
    elif q.get("due"):
        due = " " + dot(f"Said to be due {q['due']}")
    lead = f"{n} of {total}. " if total > 1 else ""
    return f"{lead}From {q['meeting']}: {q['task']}.{who}{due} Reminder?"


# ---- answers ---------------------------------------------------------------------------------------------------
_STOP = re.compile(r"\b(stop|that'?s (all|enough)|enough|cancel|quit|finish(ed)?|end (it|this))\b")
_DISMISS = re.compile(r"\b(not mine|not for me|dismiss|drop it|delete|remove( it)?|not needed|ignore( it)?|forget it)\b")
_PARK = re.compile(r"\bpark\b")
_TASK = re.compile(r"\b(task|plan it|schedule it|put it on)\b")
_YES = re.compile(r"\b(yes|yeah|yep|sure|ok(ay)?|please|do it|sounds good|go ahead|remind me)\b")
_SKIP = re.compile(r"\b(no|nope|skip|pass|not now|later|leave it|next( one)?|don'?t)\b")


@dataclass
class Decision:
    action: str                  # reminder | task | park | dismiss | skip | stop | unclear
    day: str | None = None       # YYYY-MM-DD
    hhmm: str | None = None
    said: str = ""               # what PIP says back


def understand(text: str, q: dict[str, Any], now: datetime, tz: ZoneInfo) -> Decision:
    low = re.sub(r"[^\w\s:']", " ", (text or "").lower()).strip()
    today = now.astimezone(tz).date()
    if not low:
        return Decision("unclear")
    if _STOP.search(low):
        return Decision("stop", said="Okay, I'll stop here. The rest are waiting in the app.")
    if _DISMISS.search(low):
        return Decision("dismiss", said="Okay, dropped.")
    if _PARK.search(low):
        return Decision("park", said="Parked for later.")
    as_task = bool(_TASK.search(low))
    when = parse_when(low, now, tz)
    if when is not None and when.local is not None:
        local = when.local
        has_clock = bool(re.search(r"\d|noon|midnight", when.matched_text))
        hhmm = local.strftime("%H:%M") if has_clock or when.matched_text.strip() in (
            "morning", "afternoon", "evening", "tonight") or "in " in when.matched_text else (
            q.get("due_time") or DEFAULT_HHMM)
        day = local.date()
        at = datetime.combine(day, time(int(hhmm[:2]), int(hhmm[3:5])), tz)
        if not as_task and at <= now.astimezone(tz):
            day += timedelta(days=1)  # "at 9" said in the evening: tomorrow at 9
        return _made("task" if as_task else "reminder", day, hhmm, today)
    if as_task or _YES.search(low):
        day = date.fromisoformat(q["due_date"]) if q.get("due_date") else today + timedelta(days=1)
        if day < today:
            day = today + timedelta(days=1)
        hhmm = q.get("due_time") or DEFAULT_HHMM
        if not as_task and day == today and hhmm <= now.astimezone(tz).strftime("%H:%M"):
            day = today + timedelta(days=1)
        return _made("task" if as_task else "reminder", day, hhmm, today)
    if _SKIP.search(low):
        return Decision("skip", said="Skipped. It stays in the app.")
    return Decision("unclear")


def _made(action: str, day: date, hhmm: str, today: date) -> Decision:
    when = spoken_day(day, today)
    if action == "task":
        return Decision("task", day.isoformat(), hhmm, f"Planned as a task for {when}.")
    return Decision("reminder", day.isoformat(), hhmm, dot(f"Reminder set for {when} at {spoken_time(hhmm)}"))


_WANTS = re.compile(r"\b(summar(y|ise|ize)|recap|wrap up|review)\b.{0,25}\b(my |the |to)?(day|today)\b|"
                    r"\b(daily|day|evening) (summary|recap|review|briefing)\b|\bhow (was|did) my day\b")


def wants_summary(text: str) -> bool:
    """A voice message that asks for the day summary ("PIP, summarize my day") instead of planning."""
    low = (text or "").lower()
    return bool(_WANTS.search(low)) and len(low.split()) <= 12
