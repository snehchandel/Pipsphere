# Pipsphere API: connect your own app

Pipsphere runs on your computer (Windows or Mac) and keeps everything there: meetings (audio, transcripts, speakers, summaries,
action items), tasks, the calendar, reminders and alarms. Anything you build, such as an iPhone or Android app,
a script or an AI assistant, can use it through this API. You don't need a cloud account: your app talks straight
to your own PC.

- **On the same PC:** `http://127.0.0.1:18421/api/v1/...`
- **From a phone or another computer at home:** `https://<your PC>:18424/api/v1/...` (turn on
  *Settings > Apps & phones > Reachable on my home network*; the page lists the addresses)
- **From anywhere:** the same through Tailscale (`tailscale serve`) or another tunnel you trust

Interactive reference (every route, try-it-out): `http://127.0.0.1:18421/api/docs`.

---

## 1. Get a key (pairing)

1. In Pipsphere: **Settings > Apps & phones > Your own app** (on another device). Pipsphere shows a code such as `K7QM-2XRA` (valid 10 minutes, one use).
2. Your app sends it:

```http
POST /api/v1/pair
Content-Type: application/json

{"code": "K7QM-2XRA", "name": "My meeting app"}
```

```json
{"key": "pip_3n8...", "app": {"id": "app_…", "name": "My meeting app", "scopes": ["meetings:read", "meetings:write", "record"]},
 "api": "/api/v1", "version": 1}
```

   The reply also has `"addresses": {"name": "desktop-ab12.local", "port": 18424, "ips": [...], "urls": [...]}`.
   **Keep all of them.** Home routers often give the PC a new IP after a restart; the `.local` name stays the same, so
   try the address that worked last, then the `.local` name, then the others. Pipsphere's certificate covers the name too.
3. Store the key safely (Keychain on iOS, Keystore on Android). Send it on every call:
   `Authorization: Bearer pip_3n8...`. On WebSockets, where browsers can't set headers, use `?key=pip_3n8...`.

You can also make a key directly in *Settings > Apps & phones > Your own app* (on this PC) and paste it into your app. The user can change an
app's permissions or remove it at any time, and a removed key gets `401` from then on.

### Permissions

| Scope | Allows |
|---|---|
| `meetings:read` | list meetings, transcripts, summaries, action items, search, questions, audio, exports |
| `meetings:write` | upload recordings, rename, speakers, re-transcribe, summaries, action items, delete |
| `record` | start / pause / stop recording on the PC, stream audio from your app |
| `tasks` | tasks, focus timer, calendar, reminders, alarms, notes, tags, questions about the day (`/agenda/ask`; saved chats stay closed to keys) |
| `notes:read` | read notes only: `GET /notes` (every page, newest change first) and `GET /notes/{id}` (its Markdown); phones get it; a `tasks` key includes it |
| `events` | the live event WebSocket |

Settings, the PIP board, firmware and the list of apps are never open to keys. A call without the permission it
needs gets `403` with the scope's name in `detail`.

`GET /api/v1/me` returns your app, its scopes and the API version.

### HTTPS from another device

The home-network address uses a certificate made by Pipsphere's own small certificate authority. The authority is
limited to private addresses and `.local` names, so it can't vouch for any web site. To trust it:
- **Your own app:** pin it. Download `https://<PC>:18424/phone/pip-ca.crt` once while pairing and trust only that
  CA for this host. Or let the user install it as below.
- **iPhone:** open `/phone/pip-ca.crt` in Safari → *Settings > Profile Downloaded > Install*, then
  *Settings > General > About > Certificate Trust Settings* → turn on "Pipsphere on …".
- **Android:** *Settings > Security > Encryption & credentials > Install a certificate > CA certificate*.

---

## 2. Meetings

| Call | What it does |
|---|---|
| `GET /meetings` | all meetings, newest first (`id, title, started_at, duration_s, status, summary_status, speaker_names, archived`) |
| `GET /meetings/{id}` | one meeting: `speakers[]`, `segments[]` (`start_s, end_s, speaker_key, text`), `summary`, `notes` |
| `GET /meetings/{id}/audio` | the recording (WAV) |
| `GET /meetings/{id}/export?format=md\|txt\|srt\|json` | transcript and summary as a file |
| `GET /meetings/search?q=budget` | full-text search, best passages first |
| `POST /meetings/ask` `{"question": "..."}` | an answer from the matching passages (AI on the PC) with sources; optional `"topic"`, `"person"`, `"series"` or `"folder"` (id, name or `none`) reads only those meetings (`fallback: true` = nothing matched, the newest notes were read); `@Name`, `@Title` (a series) or `@Title (YYYY-MM-DD)` in the question picks those people and meetings exactly |
| `GET /meetings/mentions` | what a question may @mention: `people` (name, meetings), `meetings` (id, title, date, `label` to put after "@"), `series` (title, meetings, last) |
| `GET /meetings/actions` | action items from every meeting |
| `GET /meetings/sources` | which tasks, reminders and parked notes came from which meeting: item id -> `meeting_id`, `title`, `kind` |
| `PUT /meetings/folder` `{"ids": ["..."], "folder_id": "..."}` | move meetings into a folder (`null` = out of it) |
| `PATCH /meetings/{id}/actions/{i}` | change an action item's `status`, `owner`, `due_date` |
| `DELETE /meetings/{id}/actions/{i}?task=...` | delete an action item for good; the ones after it move up, so pass its words in `task` (409 when it was already made into a task, reminder or parked note) |
| `POST /meetings/import?filename=call.m4a&title=Call` | upload a recording (the request body is the file) |
| `POST /notes/import?filename=idea.m4a` | upload a voice memo as a **note** (body = the file; permission `record`): transcribed, tidied and summarised on the PC; `GET /notes/record` shows its progress |
| `POST /meetings/{id}/retranscribe` | transcribe again (another model or language) |
| `POST /meetings/{id}/trim` | `{"start_s": 120, "end_s": 4500}` (either may be left out): keep only that part of the recording, redo the summary; the lines kept move to the new start |
| `POST /meetings/{id}/untrim` | put the trimmed audio back and transcribe the whole recording again |
| `POST /meetings/{id}/summarize` `{"template": "standup"}` | make the summary again in a chosen format |
| `GET /meetings/templates` | the summary formats |

A meeting's `status` goes `RECORDING → QUEUED → TRANSCRIBING → READY` (or `FAILED`). After that, `summary_status`
goes `QUEUED → SUMMARIZING → READY`.

Upload example (curl):

```sh
curl -k -H "Authorization: Bearer $PIP_KEY" --data-binary @call.m4a \
  "https://192.168.1.20:18424/api/v1/meetings/import?filename=call.m4a&title=Client%20call"
```

---

## 3. Recording

| Call | What it does |
|---|---|
| `GET /recording/sources` | microphones on the PC, "this PC's sound", whether Pipsphere or a phone is recording |
| `PUT /recording/default-mic` | the app's default microphone `{"mic": "pip"}` (Pipsphere when connected, else the PC's default) or a microphone id; `/recording/sources` returns it as `default_mic` and what it means now as `default_now` |
| `POST /recording/start` `{"mic": null, "system_audio": true, "title": ""}` | record on the PC (mic = you, PC sound = the call, on separate tracks) |
| `POST /recording/pause`, `/recording/resume`, `/recording/stop` | control it |
| `GET /recording` | what is recording now, elapsed time, input levels |
| `WS /ws/record?key=…` | **stream audio from your app** (below) |

### Streaming from your app

Open `wss://<PC>:18424/ws/record?key=pip_…`, then:

1. Send a JSON text message: `{"type": "start", "title": "Lunch with Sam", "format": "pcm16", "rate": 16000}`.
   `format` is `pcm16` (raw little-endian mono) or `webm` / `ogg` / `mp4` (what `MediaRecorder` or
   `AVAudioRecorder` produce: send the chunks in order).
2. Pipsphere answers `{"type": "started", "meeting_id": "m_…"}`.
3. Send audio as binary messages. 20–500 ms per message for PCM, or each encoder chunk as it comes.
4. `{"type": "pause"}` / `{"type": "resume"}` as needed. To finish: `{"type": "stop"}`. Pipsphere replies
   `{"type": "stopped", "meeting_id": …}`, and the meeting is transcribed and summarised.

If the connection drops, open it again and send `{"type": "resume_meeting", "meeting_id": "m_…"}`. The audio
carries on in the same meeting. A meeting left with no audio for 3 minutes is closed and
transcribed.

---

## 4. Live updates

- **WebSocket** `WS /ws/events?key=…` (scope `events`): `{"event": "meeting_updated", "data": {"id", "status",
  "progress", "summary_status"}}` and the rest of Pipsphere's events.
- **Webhooks** for a server of yours: `POST /me/webhooks {"url": "https://…", "events": ["meeting.summarized"]}`.
  The reply holds a `secret`, shown once. Events: `recording.started`, `recording.stopped`, `meeting.transcribed`,
  `meeting.summarized`, `meeting.failed`, `meeting.deleted`. Each delivery is a JSON POST
  `{"event", "delivery", "at", "data": {"meeting_id"}}` with `X-PIP-Signature: sha256=<HMAC-SHA256(body, secret)>`.
  Check it, then fetch the meeting with your key. Pipsphere tries three times (0 s, 5 s, 30 s).
  `GET /me/webhooks` lists yours with the last status, and `DELETE /me/webhooks/{id}` removes one.

---

## 5. Tasks and calendar (scope `tasks`)

`GET /state` (focus task, steps, timer), `POST /tasks/plan {"text": "brain dump..."}` (Kimi plans it),
`GET /calendar?start=2026-12-01&days=7`, plus the reminder and alarm routes in `/api/docs`.

---

## 6. MCP (AI assistants)

Pipsphere is also an MCP server, with tools such as `list_meetings`, `get_meeting`, `search_meetings`, `ask_meetings`,
`list_action_items`, `update_action_item`, `list_summary_templates`, `summarize_meeting`, `import_audio`,
`recording_sources`, `start_recording`, `pause_recording`, `stop_recording`, `get_today` and `plan_brain_dump`.

- **HTTP:** `http://127.0.0.1:18421/mcp`. Claude Code: `claude mcp add --transport http pip http://127.0.0.1:18421/mcp`.
  From another device use the home-network address with `Authorization: Bearer pip_…`.
- **stdio** (Claude Desktop and other clients that start a command): *Settings > Apps & phones > An AI assistant*
  copies the exact config. It runs `Pipsphere.exe --mcp`, or `python tools/pip_mcp.py` from the repository.
  Set `PIP_MCP_KEY` in that config to limit the assistant to one app's permissions.

---

## Errors

`{"detail": "..."}` with a plain-English message: `401` (no or bad key), `403` (missing permission or closed
part), `404`, `409` (busy, for example a recording already running), `422` (bad input), `429` (too many wrong
pairing codes), `503` (local AI not running).
