"""The Tutorial folder: one page per tab of the app (what it is for, what you can do there, what its buttons do), plus
a "Start here" page that links them. Written once, the first time the app starts with this feature (flag
`tutorial_v1` in app_flags), so deleting the folder or a page is final. Plain Markdown, like every note."""
from __future__ import annotations

from ..storage.db import Database, utcnow
from .store import NoteStore

FLAG = "tutorial_v1"
FOLDER = "Tutorial"

TIP = ("> [!tip] These pages explain each tab of the PIP app. Edit them, add your own notes, or delete the folder "
       "when you know your way around.")
START = TIP + """

## How PIP works
- **Brain dump** whatever is on your mind. Kimi turns it into one task of small steps, plus reminders and alarms.
- **Focus** on one step at a time with a timer. PIP's screen shows the same step.
- **Today** keeps the day in view, **Review** closes it.

## The tabs
- [[Today]] - the day at a glance
- [[Upcoming]] - the next 30 days as one list
- [[Calendar]] - month, week and day views
- [[Notes]] - pages like this one
- [[Tasks]] - every task as a list, board or table
- [[Reminders]] - pings at a time
- [[Brain Dump]] - say or type it, get a plan
- [[Focus]] - the timer and the step in front of you
- [[Review]] - close the day, look over the week
- [[Meetings]] - recordings, transcripts and summaries
- [[Alarms]] - one-time and weekly alarms, spoken wake-ups
- [[PIP device]] - PIP's screen, health and firmware
- [[Settings]] - keys, voices, appearance

## Keys that work everywhere
- `Space` start or pause the timer
- `N` brain dump
- `S` cut the current step in half
- `1`-`8` switch tabs
- `Ctrl+K` search everything
"""

PAGES: list[tuple[str, str, str]] = [
    ("Today", "home", """## What it is for
The overview of your day: what you are doing now, what else is on today, and what you parked for later.

## What you can do
- See the next alarm and the weather at the top, and capture a thought in the quick-capture bar.
- **Now focusing** shows the step in progress with the time left and a bar per step.
- Today's items are coloured cards: green task, pink reminder, yellow alarm, grey done.
- Drag a task, reminder or one-time alarm between **Today**, **Tomorrow** and **Parked tangents**.

## Buttons
- **Done** - tick off the step in progress.
- **Pause / Start / Resume** - the focus timer.
- **Open Focus** - the full timer page.
- **Start focus** (hover a card) - put that task on the timer.
- **Move to today** (hover a parked item) - bring it back.
- **Promote** (a parked thought) - Kimi breaks it into steps.
"""),
    ("Upcoming", "calendar", """## What it is for
The next 30 days as one calm list, grouped into days, so nothing sneaks up on you.

## What you can do
- Filter by kind (tasks, reminders, alarms, events), by tag, or search.
- Drag a row onto another day to move it.
- The lit dot marks the next timed item from now.

## Buttons
- **+** beside a day - add something on that day.
- **Done** - tick an item off.
- **Brain dump** - plan something new.
- **Connect a calendar** - bring in Google or iCloud events.
"""),
    ("Calendar", "calendar", """## What it is for
Your time laid out: Month, Week or Day, with tasks, reminders, alarms and synced events.

## What you can do
- Click an empty hour to add a task or reminder at that time.
- Drag an item to another time or day. Drag a task's top or bottom edge to change its length.
- Click an item to edit it in the panel beside the calendar. `Esc` closes the editor.

## Buttons
- **Month / Week / Day** - change the view.
- **‹ ›** and **Today** - move through time.
- **New** (top panel) - task, reminder or alarm with a name, day and time.
- **Add on this day** - in the chosen day's panel.
"""),
    ("Notes", "book", """## What it is for
Pages you write like a document, stored as plain Markdown. Pages can hold pages, sit in folders and carry tags.

## What you can do
- Type `/` at the start of a line for blocks: headings, to-dos, lists, quote, callout, divider, code, toggle.
- Type `[[` to link another page, `@` to mention a task or reminder.
- `Ctrl+B / I / E / K` bold, italic, code, link. `Tab` indents a list item.
- Drag a block by its handle, or `Alt+Shift+↑/↓`.

## Buttons
- **New page** - in the folder you have open.
- **Record on PIP** - a long voice note with PIP's microphone.
- **Folders** - pick one to see its pages; its newest page opens. **...** beside a folder gives it a colour.
- **Add to favourites**, **Folder**, **Tags** - under the page title.
- **...** (page options) - icon, colour (shown in the sidebar too) and delete.
- **Copy as Markdown** - the whole page to the clipboard.
- **Add a page inside** - a page within this page.
"""),
    ("Tasks", "check", """## What it is for
Every task, open and done, in one place: as a list, a board (To do, In progress, Done) or a table.

## What you can do
- Group and sort, filter by folder or tag, hide done tasks, search.
- Click a task to see and edit its steps, notes, folder and tags in the panel on the right.
- Drag cards between board columns.

## Buttons
- **New task** - add one.
- **Focus** - put a task on the timer and open Focus.
- **List / Board / Table** - change the layout.
"""),
    ("Reminders", "flag", """## What it is for
Things to be pinged about at a time. PIP shows a toast, chimes and says it out loud.

## What you can do
- See reminders as Overdue, Today and Later, done ones folded away.
- Click one to change its time, add a note, or move it to a folder.

## Buttons
- **New reminder** - a name, a day and a time.
- **Make it a task** - it becomes a task on its day (the reminder goes).
- **Done** - tick it off.
"""),
    ("Brain Dump", "mic", """## What it is for
Empty your head. Say or type everything; Kimi turns it into one focus task of small steps, parked tangents,
reminders and alarms.

## What you can do
- Type here, or hold KEY on PIP and speak.
- Pick what it is about: brain dump, calendar, focus, alarms.
- Review the plan and change anything before it is saved.

## Buttons
- **Break it down** - send it to Kimi (about 20-40 seconds).
- **Accept all** - save the plan: the task, reminders and alarms.
- **Edit text** - change your words and plan again.
- **Request clarification** - add "I mean: ..." to your words.

> [!note] If Kimi cannot be reached, your words are parked, never lost.
"""),
    ("Focus", "star", """## What it is for
One step at a time. The timer, the step in front of you, and every step after it.

## What you can do
- Set the step's length with the minute chips or type any number.
- When a step is done, the step **Up next** is shown large, ready to start.
- Reorder steps with `Alt+↑/↓`.

## Buttons
- **Start / Pause** (`Space`) - the timer.
- **+5 min** - need longer? Five more minutes on this step. After the time ran out, **5 min more** brings the step back.
- **Complete step** - tick it off; the next step lines up.
- **Cut in half** (`S`) - the step becomes two; the time moves, it never disappears.
- **Break into steps** - Kimi splits the time left into small steps.
- **Restart** - this step's full time again.
- **Not done yet** - the step you just ticked off comes back with its full time.
- **Park for later** - the task goes to Parked tangents with its time left.
- **Start next step** / **Take a 5-min break** - after a step is done.
"""),
    ("Review", "flag", """## What it is for
Close the day, look over the week, and see how far you have come. Short and kind.

## What you can do
- **Shut down today**: tick what got done, move what did not, park loose thoughts.
- **Weekly review**: empty the inbox of parked thoughts and plan the week.
- **Progress**: what you finished, without streaks to break.
"""),
    ("Meetings", "people", """## What it is for
Record or import meetings; PIP writes them down, tells the speakers apart and summarises them on this PC.

## What you can do
- Play the audio and click a line's time to jump there.
- Name speakers; **Remember this voice** names them in later meetings.
- Turn action items into tasks, reminders or parked items.
- **Ask your meetings** answers questions across every meeting, with sources.
- **Graph** draws meetings, people and topics and how they connect.

## Buttons
- **Record** - on PIP, this PC or your phone.
- **Import audio** - transcribe a recording from elsewhere.
- **Detect again** - re-run speaker detection.
- **Redo on this PC / Kimi** - make the summary again.
- **Make tasks / Reminders / Park / Not for me** - decide action items.
- **Export** - Markdown, TXT, SRT or JSON.
- **Archive / Restore** - keep a meeting out of search and questions.
"""),
    ("Alarms", "calendar", """## What it is for
One-time or weekly alarms. They ring on PIP, with chimes or a spoken wake-up message.

## What you can do
- Pick **Chime** or **Spoken wake-up, then chimes**, a voice and a script.
- Any button on PIP stops the alarm.

## Buttons
- **New alarm** - time, days and sound.
- **Write with Kimi** - a 30-second wake-up message.
- **Preview on this PC** - hear the voice.
- **Test** - ring PIP now (ends by itself after 30 seconds).
"""),
    ("PIP device", "work", """## What it is for
PIP itself: a live mirror of its screen, battery and health, Wi-Fi, the wake word and firmware updates.

## What you can do
- Watch PIP's screen pixel for pixel.
- Set up Wi-Fi networks and the wake word.
- Check battery, uptime and connection.

## Buttons
- **Update PIP** (Firmware) - install new firmware over the cable or Wi-Fi.
- **Pair a PC** - connect a PC to PIP over Wi-Fi, without a cable.
"""),
    ("Settings", "work", """## What it is for
Everything you set once: the Kimi key and budget, voices, meetings, calendars, appearance and updates.

## What you can do
- Add your Kimi API key and a monthly AI budget.
- Pick PIP's voice and the wake-up voice.
- Choose Light, Dark or Like Windows.
- Connect apps and AI assistants, connect calendars, choose an Obsidian folder.

## Buttons
- **Play on PIP** - hear a voice on the device.
- **Check now** (Updates) - look for a new version of the app.
"""),
]


def seed_tutorial(db: Database, store: NoteStore) -> bool:
    """Write the Tutorial folder once. Returns True when it was written now."""
    try:
        if db.one("SELECT 1 FROM app_flags WHERE key=?", (FLAG,)):
            return False
    except Exception:  # migration 021 not applied (should not happen)
        return False
    folder = store.add_folder(FOLDER)
    with db.tx() as c:
        c.execute("UPDATE note_folders SET color='blue' WHERE id=?", (folder["id"],))
    start = store.create("Start here", folder["id"], "pin", "sky", body_md=START)
    store.update(start["id"], starred=1)
    for title, icon, body in PAGES:
        store.create(title, folder["id"], icon, body_md=body)
    with db.tx() as c:
        c.execute("INSERT OR IGNORE INTO app_flags(key, value, set_at) VALUES (?,?,?)", (FLAG, "1", utcnow()))
    return True
