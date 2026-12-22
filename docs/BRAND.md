# Pipsphere brand guidelines

**Names (ADR-077).** The app is **Pipsphere**: window titles, menus, installers, documents, permission prompts, and
anything the app does ("Pipsphere writes the note"). **PIP** is only the robot and the optional board ("PIP's screen",
"Record on PIP"). Never "PIP Companion". Say "computer", or name the system the reader is on; never Windows words on a Mac.

Pipsphere is for people whose attention wanders. The brand has one job: make the next small step feel
calm, obvious and doable. Everything below serves that job. Decision record: **ADR-069** in `docs/decisions.md` (the
v3 desktop redesign; it replaced ADR-052, which had replaced ADR-049, ADR-048 and ADR-047). The audit before and
after the redesign is in `docs/design_audit.md`.

**Look:** a compact desktop tool. A 48 px icon rail, one 40 px top bar per view, white panels with 12 px corners on a
cool near-white page, dark type, and **one** warm signal: the red-to-orange gradient that marks the main action and
whatever is live right now. Pastel kind colours say what a thing is. **Night:** the same token names on a black
page with dark panels and light type, so text never sits on a background of its own colour.

---

## 1. Principles

1. **One focal point per view.** Each view has one primary button (in its top bar) and at most one lit row (the next
   thing to do). Everything else is quiet: ghost buttons, muted metadata, no competing colour.
2. **Compact.** Rows are 32 px, panels have 12 px padding (8 px when they only hold a list), the gap between panels is
   12 px. The first item of a list sits within ~120 px of the top of the window.
3. **One of each kind.** One top bar, one panel, one panel header, one list row, one tab style, one segmented control,
   one button set, one checkbox, one select, one time input, one pill, one audio player, one toast, one time and date
   format. Build with them (§5); never make a second.
4. **Colour tells you what a thing is.** Kind pastels (task mint, reminder rose, alarm sun, event sky) on checkboxes
   and calendar blocks; the warm gradient only for the main action and live state; green only for done or linked.
5. **Hover reveals.** Rows show their actions on hover or keyboard focus; a list reads as a list first.
6. **Numbers never jump.** Times, durations, dates and counts use tabular mono figures.
7. **Kind, never loud.** Short, warm copy, errors say what to do next, no exclamation marks, no guilt.
8. **PIP is the playful part.** The robot carries the humour; the interface stays calm so the mascot can shine.

## 2. Hard limits

Every change is checked against these. They are not taste; they are the brief.

1. **No confirm dialog for one deletion.** A task, reminder, alarm or note goes at once and a toast offers **Undo**
   (also Ctrl+Z) for 6.5 s (`deleteWithUndo` in `lib/toast.ts`). Deleting a folder, a meeting or anything that takes
   other things with it may still ask.
2. **No focus stealing.** A view never moves the keyboard focus by itself except into a field the user just opened.
3. **No auto-dismiss while hovered.** Toasts pause while the pointer is on them.
4. **No borders of 2 px or more.** Lines are 1 px `line`; the lit row's edge is 2 px of gradient, not a border.
5. **Gradients only in G1–G5** (§3.2). Nowhere else, including no decorative gradient.
6. **Never two filled buttons in one view.** The primary lives in the top bar; everything in the view is `secondary`
   (soft fill), `outline` or `ghost`. A dialog may have its own one primary.
7. **Nothing floats over content.** No floating action bars, pills or format bars. Toasts and notices sit in the
   bottom-right region; Ask PIP is a side panel that pushes the view; popovers open from what you clicked.
8. **Tokens only.** No hex, no `rounded-[Npx]`, no `text-[Npx]` in components (geometry such as grid positions may
   be inline styles). Meeting speaker colours are data and stay in `lib/meetingFormat.ts`.
9. **No browser-default controls.** No native `<select>`, date/time input, checkbox or `<audio controls>`: use
   `Select`, `DateInput`, `TimeInput`, `Checkbox`/`KindCheck`, `AudioPlayer`.
10. **No spinners for quick actions.** A save, tick, move or delete updates the view at once (optimistic) and rolls
    back with a toast if it fails. Spinners are for work that takes seconds (planning, transcribing, importing).

Also never: serif headings, warm cream or stone backgrounds, terracotta, indigo-to-purple, tracked-out capitals
anywhere except panel titles (§4), emoji as icons, another company's look, logo or names, film or game characters as
PIP's friends (ADR-025).

## 3. Colour

### 3.1 Tokens

Colours are named by **job**, so one component works in both palettes. They are Tailwind tokens in
`host/desktop_ui/src/index.css` (`bg-paper`, `text-muted`, `bg-tint-task`, ...).

| Token | Job | Light | Dark |
|---|---|---|---|
| `paper` | The page behind the panels | `#f3f4f6` | `#0c0c0c` |
| `paper-2` | Soft fills, hover, secondary buttons | `#e9ebef` | `#1c1c1a` |
| `surface` | Panels, inputs, menus, dialogs | `#ffffff` | `#171715` |
| `ink` | Headings, titles, selected text | `#17191d` | `#f3f3ef` |
| `ink-2` | Body and list text | `#3a3e46` | `#c8c8c2` |
| `muted` | Metadata, counts, placeholders | `#585e69` | `#9a9a92` |
| `done` | Completed items (strikethrough + tick) | `#626874` | `#8e8e86` |
| `line` / `line-strong` | 1 px dividers / input edges | `#dfe2e7` / `#c6cbd3` | `#2a2a26` / `#3a3a34` |
| `accent-soft` | **The selected fill** (tab, segment, row, day, page) | `#eceef2` | `#262624` |
| `accent` | The selected indicator (2 px) and focus ring | `#17191d` | `#f3f3ef` |
| `timer` | The time left on the timer pie | `#f24a00` | `#ff6a1f` |
| `today` | Today's date numeral and underline, the now-line | `#c42318` | `#ff6a5c` |
| `side` / `side-ink` | The rail and its icons | `#fbfbfc` / `#17191d` | `#080808` / `#f7f7f5` |
| `tint-task` / `-event` / `-reminder` / `-alarm` (+ `-ink`, `-sub`) | Kind fills: checkboxes, calendar blocks | mint / sky / rose / sun | deep versions |
| `ok`, `danger`, `event`, `highlight` | Done/linked, errors/recording, synced events, search hits | | |

Contrast (WCAG 2.1 AA, measured with a script): every text pair passes 4.5:1 in both palettes; white text on the
action gradient is at least 4.9:1 (light) and dark text 6.7:1 (dark).

### 3.2 The warm gradient: G1–G5 only

One gradient family, red `today` into orange `timer`, used for exactly five jobs:

| | Job | Where |
|---|---|---|
| **G1** | The one primary button | `Button variant="primary"` (`bg-grad-action`) |
| **G2** | A running timer | the timer pie / `Dial` |
| **G3** | A recording in progress | the recording dot and level meter (`LiveMeter`) |
| **G4** | A moving progress meter | step progress, transcription progress (`bg-grad-live`, `-ok` when done) |
| **G5** | The lit row: the one next thing | `.lit`: a 2 px gradient edge + a faint glow (`--grad-glow`) |

Motion stops when reduced motion is asked for and while the window is in the background (`html.window-blur`).

### 3.3 Selected, today, kinds

- **Selected** (a tab, segment, row, day, page, folder, menu item) is always the same: `accent-soft` fill, `ink`
  text and a 2 px `accent` indicator (under a tab, left of a row or rail icon). Never red, never outlined, never a
  white raised tile.
- **Today** is a red numeral with a 2 px underline (date strip, calendar day header, month cell) and the red
  now-line. Never a filled red block, never a tinted column.
- **Kinds** keep fixed colours everywhere: the checkbox square (task) or circle (reminder) takes the kind's tint; an
  alarm shows its clock, a meeting item its people icon, an event its calendar icon. Each kind also has one strong
  mark colour (`kind-task` green, `kind-reminder` pink, `kind-alarm` amber, `kind-event` blue, `kind-meeting`
  violet) for dots, pill icons and the date-strip bars. Every row in a list shows what it is by its
  **coloured kind icon** alone, at the very start of the row (`KindIcon`: task check-square green, reminder bell
  pink, alarm clock amber, event calendar blue, meeting item people violet); no kind pill, no kind word (the word is
  the icon's tooltip and screen-reader name). The tick box closes the row in its own column after the time
  (`ListRow tick`), coloured by kind; rows that cannot be ticked keep the column empty, so everything lines up. Important = a red flag icon (ADR-071 amended, replaces D8). Same on Plan and in a meeting's action items (made into a task
  or reminder = its icon). Pane toolbars stay on one row: in a narrow pane the menu words drop to icons (container
  queries), still read out.
- **Meeting source pill (a standing rule, ADR-071):** every item whose source is a meeting (a task, reminder or
  parked note made from an action item, an action item still to decide) shows a violet pill naming the meeting,
  on **every** tab and list, and that pill is **always clickable** and opens the meeting. Use `MeetingPill`
  (`components/ui/pill.tsx`; it looks the item up in `GET /meetings/sources`) or `SourcePill` for a task; never
  write the meeting name as plain text or as an icon only. A new list or row type must pass the item's id to it.

### 3.4 The lit key (hardware-panel rule, ADR-071)

On a panel of grey keys, the one that matters is the coloured one. When an item is hovered, focused or opened, its
row actions appear as grey icon keys and **one** of them, the action that matters for that item, is the lit key:
`RowAction primary` / `.key-primary`, an orange key with its word (Focus on a task or a reminder for today, Task on
an action item to decide, Open elsewhere). The running Now focusing card's lit key is **Open Focus**, Upcoming's
**Next up** card has one too. Never two lit keys in one row or card. Orange `#d93f00` carries white text at 4.5:1;
dark mode uses `#ff6a1f` with near-black text. Delete is always a grey key that turns red on hover, with Undo.

## 4. Type, shape, space

- **Font:** Figtree (variable, SIL OFL, bundled through `@fontsource-variable/figtree`), fallback Segoe UI.
  **Mono:** Cascadia Mono (fallback Consolas) with tabular figures for times, dates, durations and counts.
- **Scale** (`index.css`, ADR-071 one step up from v3): 12 px `text-2xs`, 13 px `text-xs` (metadata), 15 px
  `text-sm` (rows, body), 16 px `text-base`, 17/20 px `text-lg`/`text-xl`, 34 px `text-hero`. View title
  (`.page-title`) 21 px / 700 with tight tracking; `.doc-title` 26 px. Large numerals (day counts, the Next up time,
  the focus step) are 22-34 px bold. Weights: 400 body, 500 row titles, 600-700 titles.
- **Panel titles** (`.panel-title`, `PanelHeader`) are the one place for capitals: 12 px / 600, uppercase, a little
  tracking, `muted`, with a mono count after them (D3). Everything else is sentence case.
- **Corners:** panels 14 px (`rounded-panel`), rows 10 px (`rounded-row`), controls 8 px (`rounded-control`),
  inner marks 4 px (`rounded-inner`), pills and dots full.
- **Space:** panel padding 12-16 px (8 px for a list), 12 px between panels, 44 px rows, 52 px top bar, 64 px rail.
- **Depth:** panels are white sheets with a hairline and a soft lift (`shadow-card`); dark mode grades page,
  panel and raised surfaces. Menus, popovers and toasts use `shadow-raised`. Focus is a 2 px `accent` outline.
- **Icons:** Lucide, 16–20 px (rail 20, rows 16-18), 2 px stroke; 2.3-2.4 on a lit key or a pill.

## 5. Components (`host/desktop_ui/src/components/ui/`)

| Component | File | Use |
|---|---|---|
| `TopBar` | `shell.tsx` | Every view's one bar: title + muted meta (count or date), optional `tabs`, then ghost actions and the one `primary`. Portaled into the shell's 40 px header. |
| `Panel`, `PanelHeader` | `shell.tsx` | The one surface (`list` for 8 px padding). Header: optional fold chevron, uppercase title, mono count, note, ghost actions. |
| `ListRow`, `RowAction` | `listrow.tsx` | 44 px row: check or icon, title, inline note, `check` = `KindIcon`, `pills` (meeting source), `tick` = the tick box after the time, tags, hover actions beside (never over) the time, icon columns, mono time, `lit`. `RowAction primary` = the lit key (§3.4). |
| `Tabs` | `controls.tsx` | Views of the same content (List / Board / Table, kind filters). Selected = accent-soft + 2 px underline. Ctrl+Tab with `hotkeys`. |
| `Segmented` | `controls.tsx` | A choice inside a form (destination, repeat). Same selected style. |
| `Button` | `button.tsx` | `primary` (G1, one per view), `secondary` (soft fill), `outline`, `ghost`, `danger`. Heights 28/32/36. |
| `IconButton` | `controls.tsx` | Ghost 28 px icon with a label and optional shortcut in its tooltip. |
| `Checkbox`, `KindCheck` | `controls.tsx` | The only checkboxes (`role="checkbox"`); `KindCheck` takes the kind's tint and shape. |
| `Select`, `Popover` | `controls.tsx` | Button + listbox; menus. Never a native select. |
| `TimeInput`, `DateInput` | `controls.tsx` | Follow the Windows regional clock (D10). A time is typed or picked from a 15-minute list that opens under the field. |
| `Pill`, `MeetingPill`, `Badge` | `pill.tsx`, `primitives.tsx` | `KindIcon` (kind as a coloured icon), the clickable meeting source pill (§3.3), user tags and the few status words. |
| `AudioPlayer`, `LiveMeter` | `listrow.tsx` | The one player (play, scrub, time, speed); the recording level (G3). |
| `ToastRegion`, `toast()` | `shell.tsx`, `lib/toast.ts` | Bottom-right, ink, pauses on hover, optional action (Undo). |
| `formatTime`, `formatDate` | `lib/format.ts` | The only time and date formats. |

## 6. The shell (`components/AppShell.tsx`)

- **Rail:** 64 px of icons (Today, Upcoming, Calendar, Notes, Tasks, Reminders, Brain Dump, Focus, Plan, Meetings,
  Alarms), the current one with the selected style; at its foot the side-panel pin, PIP device (with its link dot:
  green linked, grey standalone, red service offline), Settings, light/dark and the shortcut card. Ctrl+B or the pin
  widens it to 232 px with labels and a folded **Pinned and recent** list (D1).
- **Top bar:** 52 px. The view's `TopBar` on the left and right, then search (Ctrl+K) and **Ask PIP**.
- **Ask PIP:** a 380 px side panel that pushes the view (Ctrl+\\ or `/`), collapsed by default everywhere (D7); on
  Today it holds the day chat, elsewhere a new chat; "Open as page" moves it to its own page.
- **Notices and toasts:** bottom right, never over the title; they move left of Ask PIP when it is open.

## 7. Keyboard

Ctrl+K search · Ctrl+N new item in the current view · Ctrl+Z undo the last delete · Delete/Backspace on a selected
row (never while typing, D6) · Ctrl+\\ Ask PIP · `/` Ask PIP (outside chat pages) · Ctrl+B rail · Ctrl+1–9 views ·
Ctrl+Tab next tab · j/k next/previous row · Esc closes the popover, panel or editor. The `?` card at the foot of the
rail lists them.

## 8. View notes

- **Today:** top bar "Today · date", next alarm and weather; primary **Start focus** (Open focus while running). One
  panel: the date strip (weekday over a 20 px date, under it a small stacked column of what is open, coloured by
  kind), the day's counts as tiles (Tasks, Reminders, To decide, Events, Next alarm; each opens its tab), Now
  focusing (idle: one dashed line; running: a large card with a 112 px dial, the step at 24 px, step bars and the
  lit **Open Focus** key), the day's rows with kind icons and meeting pills and the lit Focus key on hover. Right: Parked
  and Tomorrow, folded panels.
- **Upcoming:** kind tabs with counts; a **Next up** card (time as the hero, a countdown, pills, its lit key); then
  one panel per span, each with its own colour band, icon and title: Overdue (red), Today (signal red-orange),
  Tomorrow (blue), This week (violet), Later (grey; folds per month this year, one fold per later year that opens
  to its months, a month opens to its days; the first open, a closed fold shows its count per kind; no coloured side
  band on these panels, the icon chip and title colour tell them apart). Rows carry kind icons and meeting pills.
- **Calendar:** range title, Previous / Today / Next, a view menu and filters; primary **New <kind>** with a menu of
  kinds. 56 px an hour by default: drag the hour labels or Ctrl + wheel over the grid to change it (32-160 px,
  remembered). Overlapping blocks share lanes per cluster, the time shows on blocks of 34 px or more, today = red
  numeral + now-line.
- **Tasks:** List / Board / Table tabs; primary **Add task** (inline composer); group, sort and filter as small
  selects; the first open row lit; Done folded.
- **Reminders, Alarms:** primary New; the next one lit; delete with Undo.
- **Notes:** primary **New page** (Ctrl+N); the format bar is docked under the page's bar, never floating; page delete
  with Undo.
- **Meetings:** List / Graph tabs; primary **New recording**; one line per transcript line (time · speaker · text);
  the shared `AudioPlayer`.
- **Brain Dump:** primary **Break it down**, then **Accept all** once there is a plan; the destination is a
  `Segmented`; the Parsed plan panel appears only while planning or with a plan.
- **Notices:** the meeting recording notice is a dark capsule in both themes: a live dot, "Recording a meeting / On
  PIP · hold KEY to stop", a small level meter, the time at 22 px and **Open**.
- **Focus, Plan, PIP device, Settings, folders:** top bar title; one primary at most (Settings has none).

## 9. Light and dark

The app follows Windows by default; **Settings → General → Appearance** pins Light or Dark, and the moon/sun button at
the foot of the rail switches in one click (`localStorage` `pip-theme`, applied in `index.html` before the first
paint). Both palettes share the token names, so components never check the theme; SVGs that must flip use
`var(--color-…)`. **The phone page** (`host/phone/`) uses the same colours as CSS variables and ships Figtree.

## 10. Voice

Short, plain and warm. Say what happened and what to do ("Couldn't reach Kimi. Your words are parked; try again in a
minute."). Encourage without cheering ("Step done", not "AMAZING!!!"). Empty states reassure. Examples, tests and docs
use fictional people and tasks (the repository is public).

## 11. Not covered

PIP's own 1-bit screen (DejaVu bitmap fonts, ASCII + mapped Latin-1), the device mirror (`RlcdMirror.tsx` draws the
real board) and meeting speaker colours.
