# Pipsphere: UX audit (29 Nov 2026)

Reviewed: every view of the desktop app at 1440×900 and 900×700, the phone page, and the first-run wizard, from two
points of view: someone who doesn't own a PIP board, and someone who isn't technical. Meetings puts the transcript and the note side
by side, with a toolbar on each.

## Fixed in this round

| # | Finding | Change |
|---|---|---|
| 1 | The top bar held 8 links plus a status pill and wrapped onto two rows on smaller windows. | A left sidebar (icons + labels; icons only below 1024 px). Shortcuts moved into a **Shortcuts** pop-over instead of a footer that was always visible. |
| 2 | Without a PIP board the app still talked about one everywhere: "Device", "hold KEY on PIP", "Play on PIP", the link pill, device diagnostics, wake word. | The host remembers whether a board was ever connected (`device_known`). Until then: no **PIP device** in the sidebar, no link pill, no PIP hints in Today/Focus/Brain Dump/Alarms, no "Play on PIP", and Settings › PIP device offers **Connect a PIP** instead. |
| 3 | Settings was a wall of 12 cards with no order. | Settings has sections: General, Meetings, Voice & speech, AI planning, Connections, PIP device, Weather (each link can be shared: `?section=`). |
| 4 | Connecting things (phone, app, assistant, webhook, PIP, away link) meant reading one dense card. | A step-by-step **wizard** for each, one decision per step, and a "Connected" list with Remove. |
| 5 | The Meetings page stacked a record panel, search, list and review on top of each other, so the review was below the fold. | A meetings sidebar (**New recording**, import, search/ask, a list grouped by day), and the review as a document editor: transcript left with a Copy / Recording / Speakers toolbar and the player; the note on the right with **Generate note / AI model / Template / Copy / Export**; the divider can be dragged. |
| 6 | Speakers, notes, summary and action items were tabs that hid each other. | Speakers is a dialog from the transcript toolbar. Notes became the **context box** under the transcript, which also feeds the AI summary. The note shows summary, sections, decisions and an **action-item table** together; **Plan these…** opens the triage. |
| 7 | Rare actions (archive, delete, graph, transcribe again) were full-size buttons next to everyday ones. | Moved into a **⋯** menu and the Recording menu. |
| 8 | No control over where recordings go (about 115 MB per hour). | Settings › Meetings › **Where recordings are kept**: Windows' folder dialog, move existing recordings too, open in Explorer, back to default. |
| 9 | "Connect a phone" was a QR dialog that didn't explain the certificate step. | The phone wizard has iPhone/Android tabs for that step and waits until the phone shows up, then confirms. |

## Recommended next (not done)

1. **Today** has three summaries of the same task (focus card, now-focusing strip, side panels) on small windows. Keep one.
2. **Brain Dump** and the Today input do the same thing: make Today's the main one, and turn Brain Dump into its history.
3. **Errors** come from many places (banner, toast, inline). Use one toast area for transient errors and keep banners for alarms and recordings.
4. **Empty states** on Calendar and Alarms could offer the first action ("Add an alarm") instead of a sentence.
5. **The graph** is powerful but hidden; a "Related meetings" strip on each meeting would surface the same links.
6. **Settings › Voice & speech** still mixes the voice-command model, Piper voices and the GPU pack; a "Recommended for this PC" preset would help non-technical users.
7. **Dark mode and font size**: the reflective-LCD look is light-only; a larger-text option would help.
8. **Phone page**: show the last recording's transcription status live (the API already sends `meeting_updated`).
