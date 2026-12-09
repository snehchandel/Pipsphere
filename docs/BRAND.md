# PIP brand guidelines

PIP is a desk companion for people whose attention wanders. The brand has one job: make the next small step feel
calm, obvious and doable. Everything below serves that job. Decision record: ADR-052 in `docs/decisions.md`
(it replaced ADR-049, ADR-048 and ADR-047).

**Look:** in day mode, a light sidebar and white panels on a cool near-white page, dark type, and one signal-red
mark for today (ADR-052). Pastel fills still say what a thing is. Friendly and organised, never a generic SaaS
dashboard. **Night:** both flip: a black sidebar and dark panels with light type. The same token names work in both,
so text never sits on a background of the same colour.

---

## 1. Principles

1. **One thing at a time.** Each screen has one focal point. On Today it is the step in focus: the most raised card,
   with the timer ring. Ask PIP sits beside it and never competes with it.
2. **Colour tells you what a thing is.** Pastel cards say the kind at a glance (task, reminder, alarm, event); ink
   marks the one main action and the running timer; signal red marks today and where you are. Green only means done
   or linked.
3. **Panels, not outlines.** Content sits on white panels; items inside them are soft fills. Lines are rare and faint.
4. **Hover reveals.** Rows show their actions (start, move, park) on hover or keyboard focus, so a list reads as a
   list first, and every row reacts to the pointer.
5. **Numbers never jump.** Timers, times and counts use tabular figures in a mono face.
6. **Kind, never loud.** Short, warm copy ("Nothing here. That's okay."), errors say what to do next, no exclamation
   marks, no guilt about unfinished tasks.
7. **PIP is the playful part.** The robot carries the humour; the interface stays calm so the mascot can shine.

## 2. Never (the avoid-list)

These are the habits generic, AI-made interfaces fall back on. Check every change against them.

**Colour**
1. Warm parchment, cream or stone backgrounds (`#f6efe8`, `#faf8f5`, `#fffdf9`, `#f5f5f4`). Neutrals are cool.
2. Terracotta, rust, burnt orange or brown accents (`#c4572e`, `#d97757`, `#b45309`). The one orange is the bright
   signal `timer` (§3), and only on the timer.
3. Muddy, washed-out grey or brown secondary text. Every text colour passes 4.5:1 on its background (§3).
4. A visible border around every card, input and panel. Use the card shadow and soft fills (§4).
5. Indigo-to-purple gradients, or any decorative gradient, on dark slate. No gradients at all.

**Type**
6. Serif headings anywhere in the interface.
7. A flat type scale. Use the weight ladder (400 body, 500 secondary, 600 labels, 700 titles, 800 the greeting).
8. Proportional digits on timers, times or counters (`.tabular`, `font-mono`).
9. Tiny tracked-out CAPITAL labels over headings and cards. Labels are sentence case (`.meta`).

**Layout**
10. Wireframe grids with lines between every box.
11. Sharp corners (0–2 px) on cards, buttons or inputs.
12. A flat hierarchy where inputs, lists and the main card look the same: the focus card is raised, lists are flat
    panels.
13. Cramped padding: cards have 20–24 px, rows 10–14 px.
14. Equal 3-column bento grids by default. Columns follow priority (Today is the wide one).

**Components**
15. Tags that look like buttons. Kind pills and tags are borderless soft fills (round, with a small icon) that
    are never clicked; buttons and segmented controls have 10 px corners. Round shapes are kept for pills, dots,
    progress bars, avatars and the reminder checkbox.
16. A heavy solid block for the active item. The current page is a soft red-tinted square in the sidebar (red text),
    a soft fill in lists and segmented controls.
17. Lists without hover states. Every row reacts on hover and reveals its actions.
18. Emoji as icons or bullets. Icons are Lucide, 16–18 px, 1.75–2 px stroke.

Also never: a colour written inline in a component (add a token with a job), another company's look, logo, product
names or fonts, film or game characters as PIP's friends (ADR-025).

## 3. Colour

Colours are named by **job**, so one component works in both palettes. They are Tailwind tokens in
`host/desktop_ui/src/index.css` (`bg-paper`, `text-muted`, `bg-tint-task`, ...).

| Token | Job | Light | Dark |
|---|---|---|---|
| `paper` | The page behind the panels | `#f3f4f6` | `#0c0c0c` |
| `paper-2` | Soft fills inside a panel | `#e9ebef` | `#1c1c1a` |
| `surface` | Panels, inputs, menus, dialogs | `#ffffff` | `#171715` |
| `ink` | Headings, titles, the main action | `#17191d` | `#f3f3ef` |
| `ink-2` | Body and list text, tag text | `#3a3e46` | `#c8c8c2` |
| `ink-3` | Text of outlined buttons | `#262a30` | `#e4e4de` |
| `muted` | Secondary labels, metadata, placeholders | `#585e69` | `#9a9a92` |
| `done` | Completed items (with strikethrough and a check) | `#626874` | `#8e8e86` |
| `line` / `line-strong` | Faint dividers, inputs / outlined buttons | `#dfe2e7` / `#c6cbd3` | `#2a2a26` / `#3a3a34` |
| `accent` | Main action (ink, not a SaaS blue) | `#17191d` | `#f3f3ef` |
| `accent-hover` / `on-accent` | Hover of an accent fill / text on it | `#30343b` / `#f7f8fa` | `#ffffff` / `#171715` |
| `accent-soft` / `accent-line` / `accent-ink` | Selected fills inside a panel | `#eceef2` / `#d1d5dc` / `#17191d` | `#2a2422` / `#4a3a36` / `#ffb0a6` |
| `timer` | The time left: the timer's pie wedge and the current step's mark, nothing else. Signal orange, the one coloured control on an instrument | `#f24a00` | `#ff6a1f` |
| `today` / `today-soft` / `side-today` | The one highlight: today, now, event dots | `#c42318` / `#f6e2df` | `#ff6a5c` / `#3a221e` |
| `side` / `side-hover` / `side-active` | Sidebar / hover / the current page | `#fbfbfc` / `#eef0f3` / `#f6e2df` | `#080808` / `#161616` / `#242422` |
| `side-ink` / `side-ink-2` / `side-muted` | Sidebar text: current / items / secondary | `#17191d` / `#3a3e46` / `#585e69` | `#f7f7f5` / `#c8c8c2` / `#8d8d86` |
| `tint-task` (+ `-ink`, `-sub`) | Task cards: fill, title, secondary | `#c8efd9` `#15402b` `#29603f` | `#143b29` `#cdf3dd` `#93d6b0` |
| `tint-event` | Calendar-event cards | `#cfe6fb` `#12355a` `#285781` | `#13304f` `#d5e9fb` `#9cc7ef` |
| `tint-reminder` | Reminder cards | `#f7dcef` `#4a183c` `#7f2f6b` | `#321a2d` `#f7d5ed` `#e2a0cf` |
| `tint-alarm` | Alarm cards | `#fbe6b8` `#4a3304` `#76520c` | `#3a2a08` `#fbe8bf` `#e5c27a` |
| `ok` (+ `-soft`, `-line`) | Done, linked | `#167a3e` | `#4ade80` |
| `danger` (+ `-soft`, `-line`) | Errors, delete, recording | `#c22a2a` | `#f87171` |
| `event` (+ `-soft`, `-line`) | Calendar events in the calendar grid | `#1c6cab` | `#5cb8f5` |
| `highlight` | Search matches in transcripts | `#fff1a8` | `#6b4f0c` |

**Contrast** (WCAG 2.1, measured with a script; keep it that way): every text pair passes AA 4.5:1. Light: headings
17.6:1, body text 10.7:1, `muted` 5.5–6.5:1, `done` 4.7:1 on the grey fill, today red 5.8:1 on white and 4.7:1 on its
soft fill, sidebar items 10.4:1 and its secondary text 6.3:1, each pastel's title ≥ 9.3:1 and secondary ≥ 5.7:1.
Dark: everything ≥ 5.3:1.

**Rules**
- One solid accent button per area: Done / Start / Plan it. Everything else is outlined or ghost.
- Accent text marks state or an action ("Move to today →"), never paragraphs.
- Item kinds keep fixed colours everywhere: task mint, reminder rose, alarm sun, event sky, done grey with a check,
  parked a soft grey card. Small marks (`KindDot`) use the same hue.
- Meeting speaker colours (`lib/meetingFormat.ts`) are categorical, not brand colours.

## 4. Type, shape, space, depth

- **Font:** Figtree (variable, SIL OFL, bundled through `@fontsource-variable/figtree` so it works offline), fallback
  Segoe UI. **Mono:** Cascadia Mono (fallback Consolas) with tabular figures for timers, times, dates and counts.
- **Scale (one for every tab, the Today page's sizes; tokens in `index.css`):** page title 34 px / 700 (`.page-title`,
  used by `PageHeader` and every view's `h1`; no tight tracking); page subtitle 16 px (`text-base`, `muted`); section
  and card titles 18 px / 700 (`SectionTitle`); focus step 18 px / 700; body and list items 15 px (`text-sm`) / 400-600 /
  line-height 1.5; secondary, pills and metadata 13 px (`text-xs`) / 500 (`.meta`, same 13 px: sentence case, `muted`). Never
  write a size in px in a view: use `page-title`, `text-base`, `text-sm`, `text-xs`. Hero readouts (timer, alarm time)
  are the only exceptions. Dense grids (`TimeGrid`) may go one step smaller. Section titles carry a count chip.
- **Corners:** paper panels 26 px (`--radius-card`); rows, inputs and buttons 10 px; kind pills and user tags round
  (`Pill`); small facts in a header (next alarm, weather) and `Badge` 7 px (`--radius-tag`).
- **Space:** card padding 20–24 px; 20 px between sections; rows 8 px apart.
- **Depth:** a white panel on the page (a dark panel at night) needs no shadow. Menus and dialogs use `shadow-raised`. No
  decorative gradients, no blur, no indigo focus ring (focus is the today red).

## 5. Components

- **Buttons** (`components/ui/button.tsx`): 10 px corners. `primary` = solid ink; `outline` = paper with a `line-strong`
  border, `ink-3` text; `ghost` = text only; `danger` = outlined red. Height 32/40/48 px.
- **Sidebar** (`AppShell.tsx`): `side` (light by day, black at night) with a faint right edge. PIP's mark, then the
  views (icon + label, `side-ink-2`); the current page is a `side-active` square with signal-red text (`side-today`).
  Below them **Favorites** and **Recent** (notes and past Ask PIP chats). **Link status** below a faint divider: a dot
  and "Linked · PIP device / Simulator" (green dot), "Standalone / Disconnected" (grey), "Service offline" (red)
  (`StatusPill.tsx`). **Tools** at the foot, one row of quiet 36 px icon buttons: PIP device, Settings, light/dark and
  keyboard shortcuts; the current one is tinted like a nav item. Narrow window: icons and the dot alone, tools stacked.
- **Timer pie** (`PieTimer`; `Dial` = the pie with the time on a hub in the middle): an instrument face of 60 ticks
  (every fifth longer, `ink-2`; the rest `line-strong`) round a `paper-2` disc, a solid `timer` wedge for the time left
  that shrinks back to twelve o'clock (orange running or paused: it is the most important thing on the page), a thin ink
  index line at its edge and an ink centre dot. A break uses `ok`; with no timer the face is bare. On Focus the pie
  stands beside the time in big mono, with the step's length as minute chips (5 10 15 25 45 60) and a minutes field.
- **Step bars** (`StepBars`): one short bar per step, done = green, current = accent, to come = `line`.
- **Kind pills** (`components/ui/pill.tsx`, `Pill`): every item says what it is with a round pill, a 12 px icon
  and 12 px / 600 text, in the same colour on every page (Today, Upcoming, Calendar, Tasks): task mint, reminder
  rose, alarm sun, event sky; meeting items, repeats and user tags neutral (a user tag may take a kind colour);
  **important** is the signal red with a flag; "In focus" is ink. `PILL_OF_KIND` maps the calendar API's kinds.
- **Checkboxes** in item lists take the kind's colour: a square for a task, a circle for a reminder (important
  tasks: a red square); an alarm shows its clock instead. Done = filled ink with a tick.
- **Other metadata** (`Badge`): borderless soft fills, 7 px radius, 12 px, 500–600: they are not buttons.
- **Section titles** (`SectionTitle`): 16 px / 700 title, a grey count chip, an optional note on the right.
- **Focus items** (`FocusReadout`, `LitDot`, `Meter` in `primitives.tsx`; the design audit is in `docs/design_audit.md`):
  every tab gives its single most important item one treatment, taken from the *principles* of hardware instruments
  (never anybody's look). The item gets the **one signal colour**, the today red, and nothing else on the page
  uses it. Its **number or time is the hero readout**, in tabular mono figures (40 px). A **lit key** (`LitDot`, a
  solid red dot with a soft halo) marks it, in its list too. A **meter** shows the time gone or left, or the steps
  done, as a flat 6 px bar. **Everything else stays quiet**: no second accent, no badges competing with it. Per tab:
  the step in focus (Today, Focus: the timer pie, which keeps its own orange), today's column (Calendar: the
  reference, a lit date key, the time-gone lane and the now-line readout in `TimeGrid.tsx`), the task in focus or the
  first task due (Tasks), the next reminder (Reminders), the next alarm (Alarms), the folder's next task (folder
  pages). Status (linked, saved) keeps its green dot, never the red key. A picked row is marked with an ink ring, never red.
- **Every item opens in its home tab** (`lib/links.ts`, `hrefOf`): a task in Tasks (`?open=`), a reminder in
  Reminders (`?open=`), an alarm in Alarms (`?open=`), a meeting's action item in its meeting (`?id=`), an outside
  event on its day in the Calendar, a note in Notes. Search (Ctrl+K) finds all of them.

- **The calendar** (`CalendarView.tsx`, `TimeGrid.tsx`, `CalendarCreate.tsx`) speaks the Today page's language and
  has three panels, each with one job: **New** across the top (task / reminder / alarm, name, day, time, a task's
  length and importance; a click on an empty hour fills in the day and time), the **calendar** (the widest), and the
  **chosen day** beside it (‹ day ›, a pill per kind still open, the open items, done ones folded away, and the editor
  of the item being changed, so it stays next to its card). The range is the page title ("Dec 7 – 13", 28 px) and
  the views one segmented control. **No gridlines:** hours are spacing and their labels, the anytime band a soft
  fill, and only the now-line (red) crosses the grid. Day heads "Today 7" in red with a small ring of how much is
  done. Items are soft 10 px cards with Today's kind mark (tickable), the name at 12 px / 600 over the time at 11 px
  (red while open); a card is at least 60 px tall (two lines of name + the time) and cards that would touch sit side
  by side. Outside events take the sky tint; meeting items are dashed. 3 days is the first view; the last view picked
  is kept. In a 7-day week the mark gives its room to the name.

## 6. The Today screen

Two columns on a wide window: the day panel (wide) and **Ask PIP** (sticky, the full height). On a narrow window Ask
PIP sits between today and the later panel.

1. The title and date; on the right the next alarm and the weather as soft tags.
2. **The date picker** (`DateStrip.tsx`): the month, then a week back / **Today** / a week on and a calendar button
   that opens a month (Monday first) for any date. Below, a strip of days (a month back to three months ahead,
   stretched around the chosen day) that scrolls sideways, also with the mouse wheel, and fades at its edges:
   today filled red when chosen (a red ring otherwise), another chosen day filled ink, the month's short name over
   the 1st, a dot under days with something open. The chosen day stays centred.
3. **The summary line:** "Good morning, you have [2 reminders] [1 task] and [1 important]": kind pills counted from
   the same rows as the list below.
4. **Now focusing:** left: "Now focusing · step n of m", the step (18/700), step bars, the actions (running: **Done**
   solid + **Pause** outlined; paused: **Start/Resume** solid + Done outlined; after a step: Start next step +
   Break), Open Focus. Right: the timer ring.
5. **The day's items:** a plain list. Each row: the kind-coloured checkbox, the title (15 px / 500), then a line
   with the time and pills (kind, repeats, important, in focus, the meeting's name cut short with the full name on
   hover). Focus, move and park show on hover. Done rows: a filled box and a struck-through title; the box ticks
   them back.
6. **Later** panel: **Parked  n** ("safe for later") and **Tomorrow  n**. Everything drags between the day, tomorrow,
   Parked and Now focusing.

## 7. Light and dark

The app follows Windows by default; **Settings → General → Appearance** pins Light or Dark, and the moon/sun button
at the foot of the sidebar switches in one click (`localStorage` `pip-theme`, applied in `index.html` before the first paint).
Both palettes share the token names, so components never check the theme; SVGs that must flip use
`var(--color-…)` (the PIP mark, the meeting graph).

**The phone page** (`host/phone/`, plain HTML) uses the same colours as CSS variables, follows the phone's own
light/dark setting, and ships Figtree next to it (`figtree.woff2` + `figtree-OFL.txt`) so it needs no internet.

## 8. Voice

Short, plain and warm. Say what happened and what to do ("Couldn't reach Kimi. Your words are parked; try again in a
minute."). Encourage without cheering ("Step done", not "AMAZING!!!"). Empty states reassure. Examples, tests and docs
use fictional people and tasks (the repository is public).

## 9. Not covered

PIP's own 1-bit screen (DejaVu bitmap fonts, ASCII + mapped Latin-1), the device mirror (`RlcdMirror.tsx` draws the
real board) and meeting speaker colours.
