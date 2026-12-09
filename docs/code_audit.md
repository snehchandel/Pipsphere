# Code audit: wiring and correctness (December 2026)

A pass over how the companion app, the host service, the MCP server and the board talk to each other, and over
the host code for real bugs. Findings are ranked by severity. Each says where it is, how it fails, and the fix.
Fixed items have a regression test. Items in areas another session owns were handed to the project manager.

**Severity:** High = wrong data or a feature that never works. Medium = stale or lost data until something else
happens, or a privacy gap. Low = edge cases, robustness, hygiene.

## New automatic check: `tools/check_wiring.py`

The checker runs inside `tools/check_guardrails.py` (`gate_wiring`, also with `--skip-builds`). It fails when:

1. **UI → API:** a call in `host/desktop_ui/src` reaches no route. That covers `req("METHOD", path, body)` in any
   file (each file's own `const BASE` counts, e.g. `api/review.ts`), `fetch(`${BASE}/…`)` and URLs built for
   `<audio>`/`<img>`. It also fails when a call:
   - sends a query name the route does not declare (cache busters `t`/`v` are allowed);
   - sends a body field the route's model does not know (FastAPI drops these silently);
   - never sends a required field.

   Routes come from the app's own OpenAPI schema plus the routes hidden from it (`include_in_schema=False`), so
   the list cannot go stale. Body fields are read from object literals and from the TypeScript type of the
   parameter that is sent (`body: {…}`, `Partial<X>`, named types in any `.ts` file).
2. **WebSocket:** every event the UI compares against (`event === "x"`) is published somewhere in `host/service`.
3. **Protocol:** every frame type in `pip_protocol.h` (`pip_type_t`) exists in `protocol/frames.py` with the same
   value, and the other way round.

`--unused` lists routes no UI call reaches (today: `/me`, `/me/webhooks`, `/pair`, `/tags` POST,
`/daily-summary/history/delete`, `/review/history`; all serve connected apps, MCP or future UI on purpose).
Tests: `tests/unit/test_check_wiring.py`. Result today: 212 UI calls against 223 routes, 0 problems.

## Wiring results

| Check | Result |
|---|---|
| UI calls ↔ routes (method, path, query, body fields) | All match (checker). |
| Response shapes vs `types.ts` | Spot-checked `/state`, `/calendar`, `/meetings/actions`. No mismatch in the UI. The MCP server had three (fixed, below). |
| State-changing routes call `manager.changed()` | All device-visible changes do, directly or through a manager method, except a new meeting summary and a deleted meeting (fixed, M1). Notes, chats, app keys, settings and templates do not reach PIP and refresh their own pages. |
| WebSocket events the UI listens for | `timer_tick`, `framebuffer_updated`, `recording_updated`, `chats_updated`, `daily_summary_updated`, `meeting_updated`: all published (checker). |
| Protocol frames C ↔ Python | Identical, 0x00–0x25 + 0xE0/0xF0/0xFD/0xFE (checker). |
| Migrations | Fresh DB: 001–020 apply. Old DBs: every version from 001 to 019, with rows in it, takes the rest (new test). A copy of a real database at version 18 migrated to 20 without error (the copy was made outside the repo and deleted). Two files with one number are now refused (M3). |
| Deep links | `/tasks?open=`, `/reminders?open=`, `/alarms?open=`, `/calendar?date=&item=`, `/meetings?id=[&at=]` all open the item (one Low edge case, L4). |
| Connected-app scopes | Every route is either covered by a rule or closed to keys on purpose (`/chats`, `/folders`, `/links`, `/review/*`, `/sync/*`, settings). `/agenda/ask` leaked saved chats (fixed, M2). The `tasks` scope description did not say it grants notes (fixed, L1). |
| MCP tools ↔ REST | Three tools read or sent shapes the API does not have (fixed, H1–H3). |

## Findings

### High

**H1 MCP `get_today` never showed the focus task** (fixed)
- Where: `host/service/mcp_server.py` (`get_today`).
- How it failed: the tool read `st["task"]`, steps' `text` and status `DONE`. `/state` has `active_task`, steps'
  `title` and status `COMPLETED`. Every AI assistant was told "No focus task." even mid-focus. The tool also used
  the PC's date instead of the user's time zone.
- Fix: read `active_task`/`title`/`COMPLETED`, and take "today" in `/state`'s `timezone`.
- Test: `test_mcp_today_and_action_items_match_the_api`.

**H2 MCP `list_action_items` always said "No open action items"** (fixed)
- Where: `mcp_server.py` (`list_action_items`).
- How it failed: the filter kept statuses `None/open/undecided`. Items carry `new`, `dismissed`, `task`,
  `reminder` or `parked`, so nothing ever passed.
- Fix: an item is open when it has status `new` and is not done.
- Test: same as H1.

**H3 MCP `update_action_item` was refused for every status** (fixed)
- Where: `mcp_server.py` (`update_action_item`).
- How it failed: it sent `status` open/done/dropped as documented. The route accepts only `new|dismissed`, plus a
  separate `done` flag, so every status change got a 422.
- Fix: open → `status: new, done: false`; done → `done: true`; dropped → `status: dismissed`. Other words are
  refused with a clear message.
- Test: same as H1.

### Medium

**M1 A new summary or a deleted meeting left PIP's board and the app's day lists stale** (fixed)
- Where: `host/service/meetings/service.py` (`_save_summary`, `delete`).
- How it failed: dated, undecided action items are calendar items (kind 3). They appear on PIP's TODAY/COMING UP
  (CALENDAR_SYNC) and on every day list in the app. Neither a fresh summary nor a deleted meeting called
  `manager.changed()`. The event they sent, `meeting_updated`, refreshes only the Meetings page, so PIP and the
  Today/Calendar/Upcoming pages showed the old items until some unrelated change.
- Fix: `changed()` after a summary with dated items, and after a delete.
- Test: `test_new_summary_and_deleted_meeting_refresh_pip_and_the_app`.

**M2 A connected app could read and write saved chats through `/agenda/ask`** (fixed)
- Where: `host/service/api/routes_desk.py` (`agenda_ask`).
- How it failed: chats are closed to app keys (ADR-053). But `/agenda/ask` is open to the `tasks` scope, and it
  loaded the history of any `chat_id` into the model's prompt, so the answer could repeat it. It also appended to
  that chat. `/meetings/ask` already checked `req.state.app_key`.
- Fix: the same check. A key may ask, but its question never reads, starts or continues a chat.
- Test: `test_a_key_can_ask_about_the_day_but_never_read_or_add_to_saved_chats`.

**M3 Two migrations with the same number were silently skipped** (fixed)
- Where: `host/service/storage/db.py` (`migrate`).
- How it failed: versions are keyed by number. A second `019_*.sql` (sessions picked numbers in parallel) would
  never run on any PC, and nothing would say so.
- Fix: `migrate()` refuses twin numbers with a clear error, which every test run hits at once.
- Tests: `test_two_migrations_with_one_number_are_refused`, plus
  `test_every_migration_applies_on_top_of_each_earlier_version` (an old DB stopped at each version, with rows,
  takes the rest).

**M4 One failing job stopped the meetings worker** (fixed)
- Where: `meetings/service.py` (`_run`).
- How it failed: when a job's own error handler failed (database busy or closed: `repo.update` inside the
  `except`), the exception ended the worker thread. Meetings queued behind it waited until something new was
  queued, because only then does `_kick()` start a new worker. Seen in the test suite as
  `PytestUnhandledThreadExceptionWarning ... Cannot operate on a closed database`.
- Fix: `_run` now catches and logs each pass (`_run_one`). After 3 failures in a row it stops, and the next
  `_kick()` starts it again, so shutdown does not spin.
- Test: `test_meetings_worker_survives_a_job_whose_failure_path_fails`.

### Low

**L1 The `tasks` scope did not say it grants notes and tags** (fixed)
- Where: `host/service/access/apps.py` (`SCOPES`) and `docs/API.md`.
- How it failed: the rules give `tasks` keys `/notes`, `/tags` and `/agenda`. The text the user reads when they
  grant the scope named only tasks, the calendar, reminders and alarms.
- Fix: the description and the API guide now say notes, tags and day questions too.

**L2 Fire-and-forget asyncio tasks were not referenced** (fixed)
- Where: `host/service/api/ws.py` (`WsHub.publish` on the loop) and `host/service/services.py` (alarm ring
  sequence, post-plan scheduling, nudges).
- How it failed: the event loop keeps only weak references to tasks (Python docs). An unreferenced broadcast, ring
  or nudge can be garbage-collected mid-run: a lost WebSocket event, or an alarm that stops speaking.
- Fix: `WsHub._tasks` and `Services._spawn` hold each task until it is done.
- Test: `tests/unit/test_background_tasks.py`.

**L3 Unhandled promise in the Wi-Fi pairing card** (fixed)
- Where: `host/desktop_ui/src/components/DeviceCards.tsx` (`onDone` → `api.network()`).
- Fix: `.catch(() => undefined)`, like the card's other loads.

**L4 A Calendar deep link is ignored while the Calendar is already open** (not fixed)
- Where: `host/desktop_ui/src/views/CalendarView.tsx` (~line 181).
- How it fails: `date` and `item` are read only in `useState` initialisers. A second `/calendar?date=&item=` while
  the view is mounted is cleared without being used. No link does that today: Today's DayPanel navigates from
  another view, and search does not list events. It would bite the first link added inside the Calendar.
- Fix when needed: read the params during render with a "taken" key, as `MeetingsView` and `AlarmsView` do.

**L5 Local times built with `.replace(tzinfo=tz)` skip the DST helper** (not fixed)
- Where: `api/routes_more.py:40,65`, `api/routes_desk.py` (promote to reminder), `meetings/service.py` (convert at
  a time), `state/reconcile.py:102`.
- How it fails: a time inside the spring-forward gap (02:30 on the change day) becomes an instant that does not
  exist locally. zoneinfo maps it to the standard offset, so it shows as 03:30. An overlap time takes the first
  occurrence. This only matters for an item set inside that one hour, twice a year.
- Fix when touched: use `calendar.timeparse.resolve_local(date, time, tz)`, which shifts gap times forward and
  flags overlaps.

**L6 `daily/session.py` `_closing()` uses the PC clock** (not fixed)
- How it fails: `datetime.now().hour` picks "Rest well" or "Have a good rest of the day". When the user's time
  zone in Settings differs from Windows', the closing line can be wrong.
- Fix: `datetime.now(self.s.manager.tz)`.

**L7 `live.tsx` parses WebSocket messages without a guard** (not fixed)
- How it fails: a malformed frame would throw inside `onmessage`. Today the host always sends JSON, and nothing
  breaks beyond a console error.

### Checked, no problem found

- **SQL:** every statement is parameterised. The f-string SQL builds only column or table names from fixed
  allow-lists (`repo_tasks`, `repo_alarms`, `meetings/store`, `notes/store`, `library.delete_folder`) or from
  `sqlite_master` (`desktop.py` import).
- **Sync routes and asyncio:** every route that creates tasks or futures is `async def` (`/device/wake/test`,
  `/firmware/update`, `/daily-summary/start`). The day-summary timer start runs on the loop.
- **Device link races:** `request()` registers its ACK waiter before any await, and ACKs are dispatched on the
  loop through `call_soon_threadsafe`, so an ACK cannot be missed. State changes from worker threads reach the
  link through `call_soon_threadsafe`. The transport's `send` is under `_tx_lock`, and only the reader thread
  closes the port (BUG-023).
- **Database threading:** one connection with `check_same_thread=False`, behind an `RLock` for queries and
  transactions.
- **React:** `tsc` and `eslint` (incl. react-hooks) are clean. Render-time state updates follow React's "store
  the previous value" pattern and settle. No effect loop was found.
- **Accessibility:** a scan for `<button>`/`<Button>` with neither text nor `aria-label`/`title` found none.

## Handed over (areas other sessions own)

Sent to the project manager for routing:

- **notes-upgrade**: `views/NotesView.tsx` (~line 369). `api.createFolder(...)` has no `.catch`: a refused folder
  name is an unhandled rejection and the field is not cleared. Fix: catch it and show the error the way
  `onPromote` does.
- **productivity**: `/api/v1/review/*` is closed to connected-app keys (no rule in `access/apps.py`). If review
  rituals should be reachable by apps or MCP, add a rule (likely the `tasks` scope). Otherwise nothing to do. This
  is a design question, not a bug.

## How to re-run

```powershell
.venv\Scripts\python tools\check_wiring.py --unused
.venv\Scripts\python tools\check_guardrails.py --skip-builds
.venv\Scripts\python -m pytest tests/unit/test_check_wiring.py tests/unit/test_storage.py tests/unit/test_meeting_actions.py tests/unit/test_connected_apps.py tests/unit/test_background_tasks.py -q
```
