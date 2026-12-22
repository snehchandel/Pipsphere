# Pipsphere user manual

Pipsphere is an app for Windows and Mac. It records meetings and voice notes, writes them down and summarises them on
your own computer, and helps you focus on **one thing at a time**. It is for anyone who sits in meetings or has a lot
on their mind: a teacher, a lawyer, a student, a team lead.

**PIP** is the small desk robot in the app, and an optional ESP32 board you can add (sections marked *PIP board*).
You don't need the board: until one is connected, the app hides everything about it.

**Speech is English only.** Transcripts, voice notes and voice commands understand English. Other languages come out
as wrong English words, so don't rely on them.

## 1. Getting started
1. Download the installer from the [latest release](https://github.com/snehchandel/Pipsphere/releases/latest):
   **Pipsphere-Setup-<version>.exe** for Windows, **Pipsphere-<version>.dmg** for a Mac (see **1a**).
2. Open **Pipsphere**. A short setup asks for your name, checks your microphone and offers local AI for summaries.
   Every step can be skipped; run it again from **Settings → System → Run the setup again**.
3. Open **Meetings → New recording** and press Record. That's all you need.

When you want more, add it from the last setup screen or later in Settings:
- **Your calendar:** see **1b**. **Your phone as a recorder:** **Settings → Apps & phones → A phone**.
- **A PIP board:** **Settings → General → Have a PIP board?** Then plug it in with a USB-C cable; its screen shows
  the link within a few seconds.
- **A voice** (about 100 MB, free): on the last setup screen or **Settings → Voice & speech → Add a voice**. Pipsphere then
  reads your day summary aloud and speaks wake-up alarms; a PIP board also speaks reminders and answers. Everything else
  works without it, and alarms chime. If you used spoken alarms in 1.4, add the voice once after updating;
  Today reminds you.
- **Faster transcripts** with an NVIDIA graphics card (Windows): **Settings → Voice & speech → GPU speech** (one
  download, about 1.3 GB), then restart Pipsphere.

Closing the window only hides it: alarms and recordings go on, and the icon stays in the tray (Windows) or the menu
bar (Mac). Its menu has **Open Pipsphere**, **Record a meeting**, a start-with-the-computer switch and **Quit
Pipsphere**. Your tasks, settings, voices and meetings survive updating and uninstalling. On Windows they are in
`%LOCALAPPDATA%\PIP`.

**Updating from PIP Companion (1.4 or older):** it is the same app under its proper name. Your data, keys and *Start with
Windows* carry over; the shortcuts are renamed.

Terminal commands, restarting and checking that it runs: see **9. Starting, restarting and checking the host**.

## 1a. On a Mac
Pipsphere needs macOS 14 or newer. The download is for Apple-silicon Macs (M1 and newer); for an Intel Mac, build it
with `tools/build_mac.sh`.

**Install**
1. Open the **.dmg**, drag **Pipsphere** onto **Applications** and eject the disk image. Always open it from
   **Applications**: from the disk image or Downloads, macOS runs a temporary copy.
2. The app isn't signed with an Apple Developer ID yet, so macOS blocks it the first time: go to **System Settings →
   Privacy & Security** and click **Open Anyway**. After that it opens normally.
3. The first time you record, macOS asks for the **Microphone**: click **Allow**. It may also ask about the **Local
   Network**, for a phone or a PIP board on your Wi-Fi. Change either in **System Settings → Privacy & Security**.
   (Coming from the app called *PIP*? macOS asks again, because the name changed. Delete the old **PIP** from
   Applications.)

**Every day**
- Pipsphere sits in the **menu bar**. Click it in the **Dock** to bring the window back; **Cmd+Q** quits.
- **Start at login** (menu bar) opens it in the background every time you log in.
- To update, drag the new version onto **Applications** and replace the old one. Your data is kept.

**Good to know**
- Your data is in `~/Library/Application Support/PIP` (Finder: **Go → Go to Folder…**), logs in its `logs` folder.
  API keys are kept in the **Keychain**. An app you built yourself may ask once per build whether it may use its
  Keychain item: click **Always Allow**.
- Speech-to-text runs on the processor: a minute of speech takes about 6 seconds on Apple silicon.
- **Summaries** use Ollama for Mac, on the Mac's graphics (Metal). **Settings → Meetings** shows which models fit your
  memory. For long meetings, set Ollama's two options once in Terminal, then quit and reopen Ollama:
  ```bash
  launchctl setenv OLLAMA_FLASH_ATTENTION 1
  launchctl setenv OLLAMA_KV_CACHE_TYPE q8_0
  ```
  (They last until you restart the Mac.)
- **Recording the other side of a call:** macOS doesn't let apps record the Mac's sound directly. Install a free
  virtual audio device such as **BlackHole 2ch**, then in **Audio MIDI Setup** make a *Multi-Output Device* (your
  speakers or headphones + BlackHole) and choose it as the sound output. Pipsphere finds BlackHole by itself and keeps
  your microphone and the call on separate tracks. Without it, play the call through the speakers so the microphone
  hears everyone.
- A PIP board connected to a Mac has not been tested yet.

## 1b. Your calendar
**Settings → Calendars → Connect a calendar** (also on the last setup screen). Its events then show on Today,
Upcoming and Calendar next to your tasks.

- **Google:** open Google Calendar's settings on the web (the wizard has the link), click your calendar's name, scroll to
  **Integrate calendar** and copy **Secret address in iCal format**. Paste it. There is no Google Cloud project to make
  and no sign-in.
- **Outlook:** in Outlook on the web, **Publish a calendar** with *Can view all details* and paste the **ICS** link. A work
  or school account may not allow this.
- **iCloud:** your Apple Account email and an *app-specific password* from account.apple.com. Pipsphere can also add your
  tasks to iCloud.
- **Another calendar:** any iCal (.ics) link.

A link is read-only and read again every 10 minutes while the app is open (Google itself can take a few hours to put a
new event into it). Anyone who has the link can read that calendar, so treat it like a password; Pipsphere keeps it in the
computer's credential store. To have your tasks written into Google too, choose **Set up two-way sync** in the
wizard: that needs your own Google Cloud client.

## 2. Reading the screen
- **Top bar:** a big clock · 🔔 next alarm · 🏠 inside temperature and humidity (PIP's own sensor) · outside
  weather in °C with humidity (from the PC). The weather icon matches the sky and moves: spinning sun, moon and
  stars at night, sun or moon peeking past a cloud, drifting clouds, falling rain or drizzle, snow, a flickering
  storm bolt or fog. The inside reading can run a few degrees warm because the sensor sits next to PIP's electronics.
- **PIP:** on the Let's Focus screen the whole screen is PIP's little space station (porthole, wall terminal,
  hazard-striped deck) and your text sits on a holo-monitor on short legs. PIP never makes props appear out of
  nowhere: between two activities it walks off the edge of the screen (carrying what it was playing with) and comes
  back with the next toy. PIP
  walks behind the board (you'll see its legs underneath) and peeks out from its edge, leans on it, points at it
  like a presenter, kicks a ball under it to the far wall, runs off one side and comes back in from the other, and
  plays with props (ball tricks, kite, paper plane, block tower, guitar, umbrella in the rain, telescope, plant…),
  gets bored and sighs, checks its calendar, or walks right up to the glass and knocks to get your attention. No
  animation repeats within 2 hours there. On the other screens PIP does what you are doing: while the timer runs it acts out
  your step (writes in its notebook for "Draft the summary", is on the phone for "Call the dentist", flips pancakes
  for "Cook dinner", works out for "Go to the gym", strolls with a shopping bag for "Pick up groceries"...). When
  you pause it waits with its things, when you finish a step it holds up what it worked with. While you talk it
  listens the way you chose (calendar, notes, focus, alarm clock), while planning it transcribes then thinks, and the
  break screen's "Stretch, sip some water, look far away" is exactly what it does, in that order. When a step is lined
  up, the Let's Focus screen mixes in a preview: PIP brings that task's things and points at "Next:" on the board.
  It turns its whole body to look at the option you're about to pick, and reacts to every button press (turns, spins,
  leans in). Its little symbols (focus lines, Zzz, ?, !, hearts, notes, sparkles) are animated too.
- **Today's calendar:** double-click KEY. Today's date on a black band with how many of today's tasks are done
  ("2/4 done"), the time and a meter of how much of your day is gone (your day's start to end when End of day is set),
  the **next thing** in large type ("NEXT · in 28 min"), then a timeline of today (time, a mark for task, reminder,
  alarm, calendar event (a small calendar sheet) or meeting item to decide (a diamond), title; done items crossed out)
  with a marker for "now". Important tasks carry a **!** here, on the board and on the focus screen. **Hold BOOT** on
  this page and PIP reads your day out loud (the day summary); hold again to stop. A reminder with a note shows the
  note under its message for 10 seconds, and PIP says it too. The Let's Focus board also lists today's open items, then **Coming up** (the next days:
  "Wed 10:30 Dentist", in white on a black band so it never reads as today), with "+2 more" when there are more
  than fit, and today's date when there is room.
- **End of day:** in the app, Device → End of day, set when your day ends and when your next day starts (for example
  21:00 and 06:00) and tick the box. From the end time PIP hides today's list: the board says "Your day is done" and
  shows only Coming up, and double-clicking KEY shows Coming up instead of today's timeline. When your next day
  starts, today and Coming up are back. Items dated after midnight count as coming up until your day starts. PIP
  switches by its own clock, so this works away from the PC too.
- **Easter eggs:** every now and then PIP vanishes in a puff of smoke and one of its relatives drops by - a wind-up
  tin-toy ancestor, or a 1960s cabinet computer that prints you a "HI!". And on a really bad day (the error screen)
  PIP may lose patience with its posh potato battery (monocle, bow tie, a bulb that won't stay lit) and
  throw it off the screen.
- **Moving between screens:** screens slide like pages behind PIP (PIP itself stays where it is) — forward
  (talk → plan → focus → done, calendar) to the left, back to the right. Alarms and messages drop in from the top and lift away when you dismiss them.
- **Right:** the important thing right now (timer, step, agenda, alarm or question). On every screen except Let's
  Focus PIP keeps to the left so it never covers this.
- **Black bar at the bottom:** what the buttons do on this screen, the link icon (plus **OFFLINE** when PIP is on
  its own) and battery.

## 3. Buttons
| | What it does |
|---|---|
| **KEY click** | Start / pause the timer. On "Step Done!": start the next step. On an alarm: snooze 5 min. |
| **KEY double-click** | Show today's agenda / go back. On the Paused screen: **Restart** the step (full time again, like Restart in the app). On an alarm: dismiss. |
| **KEY hold** | Leave a voice message: first pick what it's about, then hold again to talk (see 4). Needs the PC. |
| **BOOT click** | Mark the current step done. On "Step Done!": take a 5-min break. On a question: confirm. |
| **BOOT hold 1.2 s** | **Cut the step in half** when it feels too big. Nothing is lost — the rest becomes the next step. On the home screen with no step: open **Set up PIP** (Wi-Fi with your phone, WPS, pair a PC — see 6a). On today's calendar: **read my day** out loud (needs the PC). |
| **BOOT double-click** | **Park the task for later.** It moves to Parked tangents with its steps and the time left; Resume it from the app any time. Needs the PC. |
| **KEY hold (while recording a meeting)** | End the meeting. Clicks do nothing while a meeting records, so a bumped button can't stop it. |

## 4. A typical session
1. **Voice message.** Hold **KEY** — PIP asks **"What's it about?"**:
   **Calendar** · **Brain dump** · **Focus** · **Alarms** · **Meeting** · **Note**. Click KEY to move the highlight, then
   **hold KEY** and speak; release to send (up to **10 minutes**). BOOT goes back.
   **Hands-free:** say the wake word, then the activity's name and (after a short pause or a comma) your
   message — *"Hi ESP… Meeting"* starts a meeting recording, *"Hi ESP, alarms, wake me at 7"* sets an alarm,
   *"Hi ESP, calendar, dentist Thursday at 2"*. PIP chimes softly the moment it hears the wake word; when the
   laptop has recognised the name (about a second) PIP plays a rising "go ahead" chime and shows
   **"Got it: Alarms - go ahead"** (or *recording meeting*), and keeps recording. Just start talking without a name
   and it's a brain dump. Say nothing for 3 s and you get the menu instead; from the menu, the wake word again
   talks about the highlighted option. Hands-free (wake word) messages end after a **3.5 s pause** (5 s once
   you've talked for 20 s), so thinking pauses don't cut you off; **click KEY** to send straight away.
   *"Hi ESP… Note"* is the exception: like a meeting it keeps recording through any pause, with no time limit,
   until you **hold KEY** (or press Stop in the app) - PIP shows **"Got it: recording a note"** (firmware 1.15.0+).
   (You can also type it in the app's **Brain Dump** page and
   pick the same four topics there.)
   - *Brain dump:* everything on your mind — PIP picks one task to do now and parks the rest.
   - *Calendar:* "Dentist Thursday at 2", "move gym to Friday morning".
   - *Focus:* "pause", "I need a break", "this step is too big".
   - *Alarms:* "wake me at 6:30 every weekday".
   - *Note:* say anything you want to keep - an idea, a packing list, what the plumber said. It becomes a page in
     **Notes**, tidied (see *Notes* below), and is never turned into a plan. Hands-free: *"Hi ESP, note: the shed
     key is under the blue pot"*.
2. Kimi breaks the task into 3–6 concrete steps in your own situation (the first is a 2-minute starter), gives it a
   short name that fits PIP's screen, parks side thoughts for later, and sets alarms. Planning takes ~20–40 s.
   Steps name the real places and things you mentioned ("Drive to Greenhill Nursery", "Find small tomato plants"), and each
   step says what you'll be doing (errand, computer, call...) so PIP acts out the right thing — one task can mix
   them (pull the numbers on the computer, then call Priya). Say when you'll start ("starting in 10 minutes",
   "at 2") and the task goes on the calendar at that time; PIP chimes and says **"Time to start: …"** then.
   **Reminders** now ping you the same way when they're due ("Reminder: …").
   If that start time comes while you're mid-step on *another* task, PIP stays quiet and mentions it once at your
   next break (step done, pause): **"Next: … (09:29)"** — then switch, or drag it to Tomorrow or Parked. A task you
   have already begun gets no start nudge. If you add a task while another is in progress, PIP says
   **"Added to today: …"** and keeps you on the current one.
   Add the names and acronyms you use under **Settings → Words Pipsphere should know** (e.g. OKR, Kubernetes, Priya): speech
   recognition hears them better and Kimi fixes near-misses ("cuban eighties" → "Kubernetes").
3. **Time you can feel.** While a step runs, a disc in the top-left corner shrinks like a kitchen timer, with the
   minutes left under it. At **5 minutes left** (steps of 8+ min) PIP chimes softly and turns to you; at **1 minute**
   it says **"Time to wrap up"**. Works offline too.
4. **Meetings.** Pick **Meeting** in the voice menu and hold KEY: PIP records until you **hold KEY again** — no time
   limit (the screen shows REC and the running time). The recording is saved on the PC as it goes, then transcribed
   and summarised there (nothing is uploaded). Open **Meetings** in the app to read who said what.
5. Click **KEY** to start the 2-minute starter. Click **BOOT** when done. Repeat.
6. Vague times like "Friday afternoon" are never set silently — PIP asks **Confirm Time**: BOOT to confirm,
   KEY to keep it as a parked note instead.

## 5. The Companion app
- **Today:** the overview. At the top the next alarm and the weather and a slim quick-capture bar; then **Now
  focusing** — the step in progress with a ring of the time left, a bar per step, **Done** and **Pause** (or
  Start/Resume), **Open Focus** (after a step: *Start next step* / *Break*; on a break: *I'm back*); then today as
  coloured cards (green = task, pink = reminder, yellow = alarm, grey = done; hover a card for ▶ *Start focus*, move
  to tomorrow or park),
  parked tangents and tomorrow. Parked items from a meeting show the meeting's name; hover one for **Move to today**.
  The step list and the step tools are on **Focus**. The link status (**Linked**) sits under the menu in the dark-blue sidebar; the narrow **Tools** strip next to it
  holds **Settings** (and **PIP device** once a board was connected) and the light/dark switch. **Drag** any task,
  reminder or one-time alarm between **Today** and **Tomorrow**, or onto **Parked tangents**; drag a parked item onto
  Today to start it (the row buttons do the same without a mouse). Moving the task in progress sets it down with its
  time left. **Park for later** on the
  Focus page sends the task in progress to Parked tangents; **Resume** brings it back exactly where it stopped. For a
  parked *thought*, **Promote** asks Kimi to break it into concrete steps (~20–40 s); if Kimi can't be reached the
  note simply stays parked.
- **Calendar:** Outlook-style Month / Week / Day: events are blocks with their title and time range, the
  all-day/anytime row wraps long titles (+N more expands). Week and Day show the hours of the day; click any hour to add a task or
  reminder at that time. **Drag** a task or reminder to another time or day; **drag a task's top or bottom edge** to
  change how long it is (snaps to 15 minutes). The panel **beside the grid** stays on screen while you scroll the
  hours: click an item (on the grid or in the day's list) and its editor opens at the top of that panel, next to the
  block — change its date/time, make it "anytime", or delete it; **Esc** or ✕ closes it. Below it are the selected
  day's items (a long day scrolls inside the list) and *Add on this day*. On a narrow window the panel sits under the
  grid and the editor floats at the bottom of the screen instead. Alarms are edited on the Alarms page.
- **Brain Dump:** review and edit a plan before saving it.
- **Plan:** give waiting items a day. At the top, **Pace** compares what came in with what got done each day for
  two weeks. **Needs a day** lists overdue tasks and reminders, parked notes and action items from this week's
  meetings (yours and other people's; pick *2 weeks* or *All* for older meetings). Each row shows where it came from
  and how long it has waited; sort by **Oldest first** or **Priority**, and tick **Accepted**, **Other people's** or
  **Declined and done** to show or hide those. Hover a row and press **Tomorrow**, or pick a day this week or
  **Next week** from the calendar key, or **drag** it onto a day in **This week** on the right. Change a time right in
  the lane; drag an item between lanes to move it.
- **Notes:** pages you write like a document. Type **/** at the start of a line for a menu of blocks (headings,
  to-do, bullet and numbered lists, quote, callout, divider, code, toggle), or type the Markdown yourself: `# ` a
  heading, `- ` a bullet, `[] ` a to-do, `> ` a quote, `---` a divider. **Ctrl+B / I / E / K** make the selection
  bold, italic, code or a link. Drag a block by its handle (the dotted grip) or move it with **Alt+Shift+↑/↓**; **Tab** indents a
  list item. The handle's menu also turns a block into a task, reminder or calendar item. Type **[[** to link
  another page (a name that doesn't exist yet makes a new page when you click it) - the linked page lists it under
  **Linked from**, and renaming a page updates its links. Type **@** to mention a task or reminder; clicking the
  mention opens it. Pages can hold pages (**Add a page inside**), have an icon and cover, can be favourites, and the
  last ones you opened are under **Recently viewed**. Coming back to Notes opens the page you had open last; picking
  a folder opens its newest page, and **New page** goes into the folder you are in. **...** beside a folder gives it
  a colour; a page's colour (page options) shows in the sidebar too. The sidebar stays put while a long page
  scrolls. The sort menu beside **Pages** orders the list by name (A-Z or Z-A), last edited, last opened, newest or
  oldest; pages inside a page follow the same order, and the choice is remembered. Tags sit on their own row (three shown, **+N more** for the rest). The **Tutorial** folder explains every
  tab, one page each - edit it or delete it. **Search notes** finds words anywhere in your pages. Folders
  and tags are the same as for tasks; Pipsphere **suggests tags** (your own tags you mentioned, meeting topics, tags of
  similar notes) - click one to add it. Notes are stored as plain Markdown, so the Obsidian folder can read them.
  **Voice notes** from PIP (picker → **Note**) show a **from PIP** pill and keep what you actually said under
  *What you said, word for word* (**Record 7 seconds into this page** adds speech to the page you have open). The local AI on this PC tidies them (fillers out, punctuation,
  headings and bullets) but may not add anything: if its version has numbers or words you never said, Pipsphere keeps
  your own words, cleaned up, instead. With local AI off (the voice-notes switch on the Notes page) you always get
  your words, split into paragraphs. Voice notes never go to Kimi.
  **Record on PIP** (top of the Notes page) records a long note with PIP's own microphone - no time limit, pauses
  don't end it. PIP shows the recording screen with "Note"; click **Stop** in the app (or hold KEY on PIP) when you're
  done. The PC writes down what you said and tidies it (the page shows how far it has got; a long recording takes a
  while, less with a graphics card), then opens the new page. The recording is kept on the PC; if the PC stops mid-way, the note is made
  at the next start. Needs PIP firmware 1.13.0 or newer (Device → Firmware → Update PIP).
  **Upload audio** (under Record) makes a note from an audio file you already have - a voice memo from your phone,
  a lecture, a call (wav, mp3, m4a, ogg, flac, webm...; up to 1 GB). The PC writes it down and tidies it like a
  recording, then puts a **Summary** of the main points on top, above a line; the whole recording follows below. The
  summary is checked like the tidy-up (nothing that wasn't said) and is made by the local AI on this PC only: with
  local AI off or not running you get the page without a summary. The page lands in the folder you have open, shows
  a **from an audio file** pill, and the audio is kept on the PC.
- **Focus:** the full focus timer — Start/Pause (or **Space**), **+5 min** (more time for the step, running or
  paused), **Complete step**, **Cut in half** (**S**), **Park for later** — and every step of the task (Alt+↑/↓ to
  reorder). When a step is done, the finished step is one quiet line and the step **Up next** is shown large, with
  its length; PIP's screen does the same (firmware 1.14.0). Time ran out before you finished? **5 min more** brings
  that step back with five minutes, running.
  Ticked a step off too soon? **Redo** beside a done step (or **Not done yet** right after finishing one) makes it
  the current step again with its full time; the step you were on keeps its time left and comes next.
- **Meetings:** every recorded (or imported) meeting with its date, time, length and speakers. Play the audio and
  click a line's time to jump there. Speakers Pipsphere doesn't know are **Speaker 01, Speaker 02...**: type a name and
  Save — with **Remember this voice** ticked, Pipsphere names that person automatically in later meetings. Fix a line's
  speaker from its drop-down, edit a mis-heard word, merge two speakers who are the same person ("Same person as…"),
  add a missed speaker, or tell Pipsphere how many people were there and **Detect again**. Right after transcription the
  PC writes a **summary**, decisions, action items and topics itself (local AI, free, nothing leaves the PC; see
  *Meetings: summaries, Obsidian and questions* below). **Redo on this PC** makes it again; **Kimi** asks Kimi
  instead (uses your AI budget). The summary starts with the **Outcome** (how the meeting ended) and has **Key
  points** with times you can click. **Action items:** each shows whose it is (*yours* when the owner is you —
  Settings → Meetings → *Your name in meetings*), the deadline as said and the date Pipsphere worked out from the meeting's
  date (change it if it's wrong). Tick items (yours are pre-ticked) and choose **Make tasks** (on that date),
  **Reminders** (a ping at that date and time), **Park**, or **Not for me**. Something that isn't an action item at all: the **bin** on its row deletes it (Undo for a few seconds); it leaves every list and *Generate again* doesn't bring it back. A green note under the buttons (and PIP's screen) confirms what was made and when it is due; a reminder with no date goes to the next 9:00. Items with a date also appear on the
  **Calendar** as dashed "from meeting" blocks until you decide — click one to decide there, or drag it to another
  day. **Archive** keeps a meeting but leaves it out of search, questions, action items and the calendar (Restore
  brings it back); archived meetings are listed at the bottom.
  **Ask your meetings** (top of the page) answers questions across every meeting — *"Who is sending the Q3 budget?"*,
  *"What did we decide yesterday?"*, *"What were last week's takeaways?"* — with links to where it was said; **Find**
  just lists the matching lines (no AI at all). Asking opens a **conversation** on its own page: type follow-ups at
  the bottom (*"and who owns that?"*) - Pipsphere remembers the last few questions. Every answer names the meetings and
  times it used: the **Sources** under it open the meeting at that moment. **Copy** under an answer copies it with
  its sources; **Copy conversation** at the top copies every question and answer. The conversation is kept under
  **Recent** in the sidebar (a people icon marks questions about meetings): click it any time to reopen just the
  conversation and carry on; **New conversation** starts another one, and the × under Recent deletes it.
  *Ask* answers on this PC: it reads the closest meetings one at a time (the two closest whole, the others by the passages
  that match your question), notes what helps, and answers from those notes. *Kimi* reads the relevant meetings whole (uses your AI budget).
  Questions find more than exact words: you can teach it your short forms (*"PO = purchase
  order"*, in **Settings → Meetings → Ask AI search**; the list starts empty), and once the small
  *nomic-embed-text* model is downloaded there, questions also match by meaning (*"spend"* finds talk about the
  *budget*). If nothing matches at all, Pipsphere reads your newest meetings' notes instead of giving up. It also reads the
  other meetings of the same series or topic, and when a later meeting changed a decision it says so - the newest
  meeting counts as the current state. Name the meeting and Pipsphere reads only that one: *"in the last meeting"*,
  *"my latest 1:1"*, *"the last 3 meetings"*, *"the last Orbit meeting"*, a title (*"in the Orbit Weekly Sync"*) or a
  date (*"on Dec 10th"*, *"12/10"*, *"2026-12-10"*). Name a person (*"what did Sam say about..."*) and Pipsphere reads
  their own lines first - with *"last meeting"*, the last meeting they spoke in. A misspelled word (*"vermnot"*)
  is matched to the nearest word your meetings hold. To be exact, type **@**: a list of people, meeting series and
  meetings opens and narrows as you type (*"@orb"* shows Orbit Weekly Sync); arrow keys move, **Enter** or **Tab**
  picks, **Esc** closes. *@Sam* reads Sam's own lines in the meetings Sam spoke in; a meeting with its date reads
  only that meeting; a series reads all its meetings. Follow-up questions keep the mentions of the one before.
  In **Graph**, a topic's or person's panel has **Ask about these meetings**:
  questions in that conversation read only those meetings.
  **Graph** (the tab beside **List**) draws your meetings like Obsidian's graph view: each meeting is a dark dot
  (dashed while it is still being transcribed), its summary an orange diamond beside it, people green rings and
  topics violet dots — a person or topic shared by several meetings links them. A dashed line from a summary to a
  person means they were talked about in a meeting they weren't in; dashed lines between topics join related
  subjects, and topics worded slightly differently in different meetings ("QR codes", "QR code review") are one dot.
  Click a dot to read it in the panel
  on the right: a meeting shows its transcript (with a find box), a summary shows the outcome, decisions and action
  items, a person or topic lists its meetings. Links in the panel move the graph to that dot. **Open meeting** (or
  double-click a meeting) takes you to the List to edit it; **Show in graph** on a meeting comes back. Hover a dot to
  light up its links; use the search box to find a meeting, person or topic; the chips hide or show summaries,
  people and topics; **Include archived** adds archived meetings. Drag to pan, drag a dot to move it, scroll or
  **+**/**−** to zoom, **0** fits everything, **Esc** clears the selection.
  **Export** as Markdown, TXT, SRT subtitles or JSON, or download the audio. **Import audio** transcribes a recording
  from elsewhere (wav, mp3, m4a...). Speaker detection uses a small voice model on this PC (downloaded once,
  30 MB; nothing leaves the PC): it counts the people itself and rarely splits one person into two. Older
  meetings keep the speakers you set; press **Detect again** to re-run detection on one.
- **Alarms:** one-time or weekly alarms. Sound is either **Chime** or **Spoken wake-up, then chimes**: pick a voice,
  type a script or press **Write with Kimi** for a ~30-second (70-90 word) wake-up message, and **Preview on this
  PC**. A spoken wake-up needs a voice (**Settings → Voice & speech → Add a voice**); without one it chimes. When it rings, Pipsphere speaks the script, then chimes every few seconds for **1 minute** unless you dismiss it.
  Any button on PIP (or Dismiss in the app) stops the voice and chimes immediately. **Test on device** rings PIP
  right away; a test closes by itself after **30 seconds** and never uses up the real alarm.
- **Where alarms ring:** on the PIP board when one is connected, otherwise **on this PC's speakers**; Pipsphere's window comes
  up with *Snooze* and *Dismiss*. Pipsphere must be running (its window may be closed) and the PC awake and not muted: it can't
  wake a sleeping PC. While this PC records a meeting an alarm chimes once and doesn't open the window.
- **Voice alarms by voice:** in the Alarms activity say e.g. *"wake me up at 5 for the gym with a lady's voice"*:
  Kimi writes the script, the default female wake-up voice is used (change it under Settings: Wake-up voice).
- **Confirmation:** whenever Pipsphere schedules something it shows a toast such as **"Alarm set: Wed 05:00"** on the
  screen and in the app, plays a confirm chime and says it out loud.
- **Device:** a live copy of PIP's screen and battery/health info.
- **Settings:** Kimi API key (see below), speech status, voice picker and "Play on PIP" voice test.
  **Settings → General → Appearance:** Light, Dark or *Like Windows* (*Like the Mac* on a Mac; the default); the moon/sun tile under
  **Tools** switches between light and dark in one click.
- Keyboard: **Space** start/pause · **N** brain dump · **S** cut in half · **1–8** switch views.

## 5a. Recording meetings — with PIP, this PC or your phone
Open **Meetings** (left sidebar). The meetings list on the left has **New recording**, an import button (or drop a file
anywhere on the page), and a search box that finds words or, with **Ask**, answers a question about all your meetings.
**New recording** offers three ways in (*PIP* only appears once a PIP was connected):
- **Start on this PC** records with the Windows default microphone and, ticked by default, **what this PC plays** —
  the other people on a Teams, Zoom or Meet call. *Microphone & options* picks another microphone (a headset, a USB
  or conference microphone) and has a **Test** button that listens for a moment and says whether it sounds good.
  While recording you see the time and a level bar for *You* and *The call*; **Pause** leaves that stretch out,
  **Stop** sends the meeting off to be transcribed. The two sounds are kept apart, so Pipsphere can tell the people in the
  room from the people on the call (and names the one voice on your microphone after you). The tray icon also has
  **Record a meeting on this PC / Pause / Stop recording**. Headphones give the cleanest result; with a Bluetooth
  headset's microphone Pipsphere warns you that it records at phone-call quality.
  **On a Mac** *what this PC plays* needs the free BlackHole audio device (greyed out without it); see **1a**.
- **On PIP**: hold KEY, pick **Meeting**, hold KEY again to start; hold KEY once more to stop.
- **With a phone** (iPhone or Android, on the same Wi-Fi; no app to install): **Connect a phone** shows a QR code.
  Scan it with the phone's camera; a Pipsphere page opens and connects by itself. The first time, the phone's browser warns
  that the connection isn't trusted: the page has a button to install Pipsphere's certificate once (it is only valid for
  your own network, never for web sites). Then tap **Start recording** — keep the page open with the screen on. Or
  **Send a recording** you made with Voice Memos / Recorder. On Android you can add the page to the home screen; it
  then appears in the **Share** menu. On iPhone the page explains a one-time *Send to PIP* shortcut for the Share
  menu. Connected phones are listed in **Settings → Apps & phones**, where you can remove them.
  - **Meeting or voice note:** the switch at the top of the phone page decides where a recording goes. A voice note
    is recorded on the phone and sent when you stop; Pipsphere tidies and summarises it into a page in **Notes**. If sending
    fails, the page keeps it with **Send again** and **Save to phone**.
  - **Away from home:** put Tailscale on this PC and the phone (same account) and use the Tailscale address (100.x).
    The wizard's first step asks where you'll use the phone and picks the address for you.
  - **One-time steps the wizard walks through:** a Windows Firewall rule (PowerShell as administrator; without it the
    phone says "the server stopped responding"), and the certificate with **full trust** (Settings → General → About →
    Certificate Trust Settings). Safari can skip the warning, Shortcuts and live recording can't.
  - **Home Screen icon:** it keeps its own connection, apart from Safari. Connect once from inside the icon.
  - **Shortcuts** (record and send with no page): the phone page lists a *Pipsphere note* and a *Pipsphere meeting* recipe with
    **Copy** buttons. Paste, don't type: a stray space makes Pipsphere answer "Invalid HTTP request received".
  - **Share does nothing** (or iPhone says "XPC error received on message"): the share menu for Shortcuts got stuck;
    restart the iPhone and share again.
  - Something wrong? The wizard's last step, **If something goes wrong**, lists each message and its fix.
- **Import a recording**: drag an audio or video file onto the Meetings page, or use **Import a recording**.

**Reviewing a meeting.** Pick it in the list. The **transcript** is on the left with the player (speed, **Follow**:
the transcript scrolls with the audio); click a time to listen, change a line's speaker, or fix a word with the
pencil. Its toolbar has **Copy**, **Recording** (show the file in its folder, download it, transcribe again) and
**Speakers** (name a voice once and Pipsphere recognises it later). The box under the transcript is for **context**: who
was there and what it was for. Pipsphere uses it when it writes the note, and keeps it as your notes. The **note** is on
the right: **Generate note** writes it with the AI chosen next to it (*On this PC*, *Kimi* or *Another AI*);
**Template** picks the format; **Copy** and **Export** share it. Action items are a table; **Plan these…** turns
them into tasks or reminders. Keys: **Space** play/pause, **J / L** back / ahead 5 s, **/** search, **N** next match.
Archive, delete and the graph are under **⋯**.
- **Template** shows the summary as *Standard* or as a stand-up, 1:1, project sync, retrospective,
  client call, brainstorm, webinar or lecture — or your own format (**Settings → Summary formats → New format**: name the
  sections and say what goes in each). Switching only rewrites the summary's sections (under a minute on this PC);
  action items and the calendar stay as they are. **Make again** makes the whole summary again, on this PC or with
  Kimi.
- **Where recordings are kept:** **Settings › Meetings**. Choose a folder (for example a bigger drive), and tick
  *Also move the recordings I already have* to move them along.
- **Transcribe again** (Recording menu) redoes the transcript with another speech model (for example Whisper large-v3 for another
  language). Names you gave carry over, and what you did with the action items is kept.
- **Trim the recording…** (Recording menu) is for a recording that started before the meeting or ran on after it.
  Type when the meeting started and when it ended (or take the player's position; **Listen** plays from there). The
  strip shows where people spoke - long gaps stand out - and a click on it moves the nearer edge. The dialog shows how
  much goes at each end and the first and last lines kept. Lines outside leave the transcript, speakers who only spoke
  there go too, the lines kept move to the new start (the meeting's start time moves with them), and the note is
  written again; nothing is transcribed again, so the names you gave stay. The trimmed audio is kept beside the
  recording: **Undo the trim** in the same menu puts it back and transcribes the whole recording again. Deleting
  the meeting deletes it too.

## 5b. Meetings: summaries, Obsidian and questions
- **Local AI.** Summaries and questions use a model running on your PC through **Ollama** (free, from ollama.com).
  Install it once, then open **Settings → Meetings** and choose a model from the list. Each one shows what it is
  good for, its download size, a quality rating (●●●●○) and whether it fits your PC: *Fits your GPU* (fast),
  *GPU + RAM, slower*, *CPU only, slow* or *Too big* (hidden unless you ask). Pipsphere marks one as **Recommended** for
  your PC (an 8 GB laptop GPU: `gemma4:e4b`, a 6 GB download that uses about 5 GB of the GPU). **Download & use** fetches it and switches to it when the
  download finishes; **Use** switches between downloaded models; the bin removes one from disk (not the one in
  use). Any other model from ollama.com/library can be typed in below the list. Until then summaries show *"local AI not running"* and
  you can still use **Kimi** per meeting. A meeting is never summarised by itself: when its transcript is ready,
  open it and press **Generate note** (on this PC by default; the menu next to it offers Kimi or another AI).
  Pipsphere never switches to Kimi by itself. **Summary quality:**
  *Careful* (default, about 2 minutes per meeting: it double-checks every action item against what was said) or
  *Fast* (one pass, about 40 seconds). **Meeting speech-to-text:** *Automatic* uses NVIDIA Parakeet, the most
  accurate model for meetings recorded across a room (on an NVIDIA graphics card about 1-2 minutes per hour of
  meeting, on the processor about 5-8; it downloads once, 2.5 GB). Names and terms in **Words Pipsphere should know**
  come out spelled the way you wrote them more often. The Whisper models are still there; *large-v3-turbo* uses an
  NVIDIA card. **Remove filler words** (on by default) takes out "um", "uh",
  stutters ("the the") and comma-wrapped ", you know," from transcripts and voice commands; the original words are
  kept, and **Clean up existing transcripts** applies it to meetings recorded earlier.
- **Several things at once.** Transcriptions always go first: a summary waits for them, and a long meeting is
  summarised in parts so it can pause between parts and continue later without redoing work. While Pipsphere is
  listening to or transcribing a voice command, summaries wait too. A one-hour meeting takes about a minute on a
  laptop GPU.
- **Obsidian.** In **Settings → Meetings → Obsidian vault**, pick your vault (Pipsphere suggests the ones Obsidian knows)
  and Save. Every finished meeting is written into the folder **PIP Meetings**: one note per meeting (date, people
  as `[[links]]`, topics, summary, decisions, action items as checkboxes, a link to the full transcript), the
  transcript in `Transcripts/`, a **Meetings index** and a list of all **Action items**. Write your own thoughts
  under **My notes** in a meeting's note — Pipsphere keeps them when it updates the note, and an action item you tick in
  Obsidian shows as done in Pipsphere. Deleting a meeting in Pipsphere leaves its note in the vault. Each topic gets a hub note
  in `Topics/` and each recurring meeting series one in `Series/` (meetings whose titles differ only by a date or a
  number): the current decisions and changes first, newest first, then the ones a later meeting replaced (struck
  through, tagged `#superseded`, with a link to the newer meeting), open action items and every meeting. A meeting
  note's frontmatter also has `series`, `projects` (your own words from **Words Pipsphere should know** that came up),
  `status` (open, done, archived) and `changes`.
- **Change log.** Careful summaries (and long meetings) list **Changes agreed** separately from decisions: a
  date that moved, an amount, a clause or a rule, who is included, how something is worked out - each with the moment
  it was said. Only changes the transcript shows as
  agreed or made are kept. The next meeting of a series is summarised with the previous one's decisions and open
  items as background, so it can tell what changed.
- **Folders.** Keep work and personal meetings apart: on **Meetings**, the button beside the folder list (**Move meetings
  to a folder**) moves as many as you tick, into an existing folder or a new one. These are the same folders your notes, tasks
  and reminders use. Open a folder in that list and everything on the page keeps to it: the list, **Find**, **Ask**,
  the "@" list and the graph. The question's page says *Only meetings in Work*, and that conversation stays in the
  folder when you continue it later. Pick **All meetings** to ask across everything. A meeting you record on this PC
  or import goes into the open folder; one recorded on PIP or a phone starts in **No folder** until you move it. You can also
  change the folder at the top of a meeting. Deleting a folder keeps its meetings.
- **How long an answer takes.** Asking on this PC reads the meetings one by one before it answers, so expect 10 to 30
  seconds. It can still miss a detail: the sources under each answer open the meeting at that moment.
- **Summarise with another AI.** In a meeting's **Summary** card, press **Another AI**. (1) **Transcript for AI
  (.md)** downloads the transcript with instructions for the AI at the top. (2) Give that file to any AI assistant
  (Claude, ChatGPT, ...). If it ignores the instructions, **Copy prompt** and paste that too; the prompt also works
  with the ordinary **Markdown** export. (3) Paste the AI's reply into the box, or **Choose file…** if it gave you a
  `.md` file, optionally type which AI it was, and press **Use this summary**. It replaces the meeting's summary:
  action items, due dates, the calendar and the Obsidian note update as usual, and action items you already decided
  on keep your choice. If Pipsphere says the text doesn't look like a summary, ask the AI to answer in the format from the
  prompt (headings such as *## Summary* and *## Action items*).
- **Asking with other AI tools.** The vault is laid out so any AI assistant can read it cheaply: the index first,
  then the meeting notes, and a transcript only for exact wording (see `_About these notes.md` in the folder).

## 5d. Your day, read out loud
- **Start it** from **Today → Your day** (*Read on PIP* or *Read on this PC*), by saying "Hi ESP, summarize my day",
  or every day at a time you pick in **Settings → Speech → Day summary**.
- **What you hear:** what you finished and what is still open today, open reminders and parked ideas, each of
  today's meetings with its outcome, then **what's coming up tomorrow** (times first). Nothing is made up: it is read
  straight from your tasks, calendar and meeting summaries.
- **Action items:** for each action item today's meetings left without a decision (yours first), PIP reads it and
  asks "Reminder?". Answer with a day and time ("Friday at 10", "tomorrow"), "yes" (its own due date, else tomorrow
  at 9), "make it a task", "park it", "not mine", "skip" or "stop". When PIP is connected it uses **its own speaker
  and microphone**: after each question PIP chimes and listens - just answer (KEY sends at once). With firmware older
  than 1.10, say **"Hi ESP"** and your answer instead. Read on this PC, it listens on the PC's microphone. The app shows every question
  with buttons and a date picker too. Skipped items stay in **Meetings → Action items** and on the calendar.
- **Voice:** the optional voice (**Settings → Voice & speech → Add a voice**); without one, *Read your day* offers the download. *Piper* is recommended: it barely
  touches the local AI models. *Kokoro* (more natural, a one-time ~355 MB download; only when you run Pipsphere from its source) slows meeting summaries a little
  while it speaks, so Pipsphere uses Piper by itself while a meeting is transcribed or summarised. Both run on this PC;
  nothing is sent anywhere.
- Changed your mind? Delete the reminder (or task, or parked note) and the action item is undecided again - in
  **Meetings** and in the next day summary.

## 5c. Connecting your own app or AI assistant
Settings is split into sections in a list on the left. **Settings → Apps & phones** lets other software use Pipsphere on this PC — each with its own key and only for
what you allow (read meetings, add recordings, record, tasks). Each kind has a short step-by-step wizard: **A phone**, **An AI assistant**, **Your own app** (a code for an app on
another device, a key for a script on this PC) and **A webhook**. **Reachable on my home network** opens Pipsphere to your home network over
HTTPS (every call still needs a key; the desktop app itself stays private). **AI assistants (MCP)** copies the setup
for Claude Desktop, Claude Code and others, so an assistant can search your meetings, read summaries and start a
recording. **Webhooks** tell your own server when a meeting is recorded, transcribed or summarised. Developers: see
`docs/API.md`.

## 6. Kimi AI (required for planning)
Pipsphere uses Kimi to break tasks into steps. Set it up once: **Settings → Kimi API key → paste → Test this key →
Save key**. The key is kept in Windows Credential Manager (on a Mac: the Keychain); the app shows only its last 4
characters. The model is
picked automatically: the newest *standard* Kimi model (never the pricier "highspeed"/turbo variants); you
can pin one under **Kimi model**. Your brain-dump text is sent to
Moonshot for planning.

If Kimi can't be reached, Pipsphere flashes **"AI has left the device"** and waits. Press any button to dismiss — your
words are not lost: they're saved as a parked note you can promote later.

## 6a. Wi-Fi, firmware updates, wake word, AI costs
- **Wi-Fi (no cable needed):** with PIP plugged in by USB, open **Device → Connection**, type your Wi-Fi name and
  password (2.4 GHz) and press **Connect PIP to Wi-Fi**. This also pairs PIP with this PC. Afterwards PIP can sit
  anywhere and run from any USB charger; the app finds it on your network by itself and switches back to the cable
  whenever you plug it in. The password goes to PIP only and is never stored on the PC.
- **Wi-Fi without the app (with your phone):** on PIP's home screen, hold **BOOT** for a second → **Set up PIP** →
  **Wi-Fi with my phone** (click KEY to move, hold KEY to start). PIP shows a QR code: scan it with your phone's
  camera to join PIP's own little Wi-Fi, and a page opens where you pick your Wi-Fi and type its password. PIP's
  screen shows when it is online (the page too, until PIP's hotspot closes). A PIP that has never been set up and
  never met the app offers this by itself a minute after it starts.
- **WPS button:** same menu → **WPS button**, then press the WPS button on your router within 2 minutes.
- **Pair a PC without the cable:** a PC that was never plugged into PIP can still use it over Wi-Fi. On PIP: **Set up
  PIP → Pair a PC** shows a 12-character code and PIP's address. In the app: **Device → Pair over Wi-Fi**, type both,
  **Pair**. The code works once, for 10 minutes; three wrong tries end it.
- **More than one Wi-Fi:** PIP remembers up to 5 networks and joins the strongest one in range. See **6c**.
- **Away from home (another Wi-Fi):** PIP can reach this PC over the internet from the office, a café or your phone's
  hotspot. It needs a one-time setup: see **6c. Using PIP away from home**.
- **Firmware updates:** **Device → Firmware** shows the version on PIP and any newer build on this PC (or upload a
  `.bin`). Press **Update PIP**: about 25 seconds over USB or Wi-Fi, PIP restarts by itself. If a new version ever
  fails to start properly, PIP goes back to the previous one automatically.
- **Wake word:** **Settings → Wake word**. Say **"Hi ESP"** (or Jarvis / Computer / Hi Joy) and PIP opens
  *What's it about?* — the same screen as holding KEY. Click KEY to pick, then either hold KEY and talk, or simply
  say the wake word **again** and talk hands-free; PIP stops listening after a 3.5 s pause (or when you click KEY).
  The microphone audio stays on PIP until it hears the word. *Test* checks the detector with a synthetic voice.
- **AI costs:** **Settings → AI usage & budget** shows Kimi tokens and dollars per day and this month. Set a
  monthly cap: at 80 % you get a warning, at 100 % Pipsphere stops planning (screen: *AI budget reached*) and parks your
  words until you raise the cap or the month ends. Prices per model are editable if Moonshot changes them.

## 6a2. Updates, error reports and ideas
- **Updates:** **Settings → Updates & help** shows your version and the newest one with what's new. *Check for
  updates* is on (Pipsphere looks every few hours; *Check now* looks at once). *Install updates automatically* is your
  choice (the last setup screen offers it too). With it on, Pipsphere downloads the new version, checks
  that it really comes from Pipsphere's makers (signature and checksum), and installs it when nothing is going on: never
  during a recording, a focus session, a transcription or a ringing alarm. Pipsphere closes for about half a minute and
  opens again; your data stays. With it off, press **Update now** when it suits you. After an update the card says
  so and, if the new app brings newer firmware for PIP, offers **Update PIP** (one click, ~25 s over USB).
- **Error reports:** press **Send error report** (Settings → Updates & help or General → Getting help, or on an
  error message). Write what you were doing and press **Show what will be sent**: you see every file of the report
  exactly as it would be shared. Before you see it Pipsphere removes keys and passwords, names, your tasks, notes and
  meetings, transcripts, Wi-Fi names, IP and MAC addresses and your user name in folder paths. **Save and open a
  GitHub issue** saves the zip on this PC and opens a prefilled issue page; drag the zip in and press *Submit new
  issue*. Nothing is sent until you do that (GitHub issues are public). **Save the report only** just keeps the zip.
- **Ideas:** **Suggest an idea** (same places) shares only your words and the version numbers, no logs.
- **No account needed:** **Send to the developer** sends the files you just saw to the developer's private Google Sheet.
  It isn't public. Add your e-mail if you'd like a reply.
- **Keep a list of problems** (off by default): Pipsphere notes what went wrong, on this PC only, and shows the count on
  the Problems and ideas card so you can review and send them together - or forget them.

## 6b. Error screens
If anything goes wrong or gets stuck (for example "Planning…" never finishes), Pipsphere shows a ⚠ error screen with a
short explanation instead of freezing, flashing briefly to get your attention. **Press any button to dismiss.**
The same message appears in the app with a Dismiss button and **Send error report** (see 6a2). Details are written
to `data/logs/errors.log`.

## 6c. Using PIP away from home
At home the app finds PIP on your Wi-Fi by itself. On another network (the office, a café, your phone's hotspot) the
PC cannot see PIP, so **PIP calls the PC over the internet** instead. You set this up once, at home:

1. Save the other Wi-Fi networks on PIP (**A**).
2. Make this PC reachable from the internet (**B**, **C** or **C2**).
3. Turn on **Away from home** in the app (**D**).

**This PC must stay on, with Pipsphere running and connected to the internet.** PIP only calls *this* PC (the
one it was paired with over USB).

### A. Save the networks PIP will use
Do this at home, with PIP on the USB cable or on the home Wi-Fi:
1. Open **Device → Connection**.
2. Pick the network under **Nearby networks** (what this PC's Wi-Fi sees; 5 GHz-only ones are greyed out because
   PIP uses 2.4 GHz), or type its **Wi-Fi name**, then its **Password**, and press **Save on PIP**. PIP saves it and stays on the
   network it is on now, so you add networks before you get there.
3. Repeat for each place, up to **5 networks** in all. They appear under *Saved networks*.

PIP keeps its current network as long as it works. When it loses it (you carried PIP away), it looks around and
joins the strongest saved network in range. To remove one, press the **x** next to its name.
*Forget all networks* clears the list (PIP then has no Wi-Fi until you add one again).

> **Phone hotspot:** PIP only uses **2.4 GHz** Wi-Fi. On an iPhone turn on **Settings → Personal Hotspot →
> Maximize Compatibility**; on Android pick the **2.4 GHz** band for the hotspot. Type the hotspot's name exactly
> as the phone shows it.
>
> **Café and hotel Wi-Fi** with a sign-in page (you have to tick a box in a browser) does **not** work: PIP has no
> browser. Use your phone's hotspot there instead.

### B. Make this PC reachable — with Tailscale Funnel (recommended)
Tailscale Funnel is free and needs no router changes. It gives this PC a fixed public name such as
`my-pc.tail1234.ts.net`.
1. Install **Tailscale** on this PC from tailscale.com and sign in (a free personal account is enough).
2. Open **PowerShell** and run:
   ```powershell
   tailscale funnel --bg --tls-terminated-tcp=10000 tcp://localhost:18423
   ```
   The first time, Tailscale opens a web page asking you to **enable Funnel** (and HTTPS) for your account. Approve
   it, then run the command again if needed. `--bg` keeps Funnel running after a restart of the PC.
3. Find this PC's public name:
   ```powershell
   tailscale funnel status
   ```
   It lists this PC's name ending in **`.ts.net`** (for example `my-pc.tail1234.ts.net`) with port **10000**. The
   name is the **public address** and **10000** the **public port**. The same name is shown for this PC in the
   Tailscale app and on the *Machines* page of the Tailscale website. (Funnel only allows the public ports 443, 8443
   and 10000. If you use 443 or 8443 instead, use that number in the command and in the app.)

To stop Funnel later, run the same command with `off` at the end:
```powershell
tailscale funnel --tls-terminated-tcp=10000 tcp://localhost:18423 off
```

### C. Make this PC reachable — with a port forward on your router (alternative)
Use this only if you cannot use Tailscale and you know your way around your router.
1. Give this PC a fixed address on your home network (in the router: "DHCP reservation" or "static lease").
2. In the router's **port forwarding** page, forward a **TCP** port of your choice (for example **18423**) to this
   PC's address, port **18423**.
3. Find your **public address**: the WAN or internet IP shown in the router. Most home connections get a new public
   IP from time to time, so a free **dynamic DNS** name (many routers have this built in) is better than the bare IP.
4. When Windows asks whether Pipsphere may communicate on networks, allow **Private networks**.

> If the WAN address shown in your router differs from the address a "what is my IP" website shows, your provider
> shares one public address among many customers (CGNAT) and a port forward **cannot** work. Use Tailscale (**B**).

### C2. A relay on your own home server (if you run one)
If you have an always-on server at home (a small Linux box), it can run the **PIP relay** instead. PIP and this PC
then both call the relay, and the relay joins the two calls. The PC needs no open port, no Funnel, and keeps working
when it is away from home too (a laptop at the office).
1. On the server, run `tools/pip_relay.py` as a service (Python 3.11+, nothing to install) with a **relay key**: a
   file holding 64 hex characters, for example from `python3 -c "import secrets; print(secrets.token_hex(32))"`.
2. In the router, forward **TCP 18423** to the server (not to this PC), and give your connection a dynamic-DNS name
   (for example a subdomain of a domain you own, kept up to date by the server).
3. In **D**, pick *A PIP relay on my home server*, enter the public name and port, paste the relay key, and under
   **This PC reaches the relay at** list the server's home address first, then the public name (for example
   `192.168.1.10, pip.example.org`). At home the PC uses the first; away, the second.

The relay only passes bytes along: it cannot read or change anything, because the link is still encrypted with the
key PIP shares only with this PC. The relay key just stops strangers from posing as your PC at the relay.

### D. Turn it on in the app
1. With PIP connected (cable or home Wi-Fi), open **Device → Away from home**.
2. **How PIP reaches this PC:** pick *Tailscale Funnel* (for **B**), *Port forward on my router* (for **C**) or *A
   PIP relay on my home server* (for **C2**, with its own fields: see there).
3. **Public address:** the `….ts.net` name (B) or your public IP / dynamic-DNS name (C). Only the name, without
   `https://`. (Pasting `my-pc.tail1234.ts.net:10000` into this field also works: the app splits off the port.)
4. **Public port:** 10000 (B), or the port you forwarded on the router (C).
5. **Local port:** leave **18423** unless you changed it in the Funnel command or the port forward.
6. Press **Turn on**. The card shows *This PC: Listening on port 18423*, and PIP learns the address right away.

**Try it once before you rely on it:** power PIP from a power bank, turn on your phone's hotspot (saved in **A**)
and take PIP out of reach of your home Wi-Fi (or try it at the office). About half a minute after PIP joins the
other network, the **Connection** badge in the app reads **Away link**.

### What you see
| Where | Shows | Meaning |
|---|---|---|
| Connection badge | **USB cable** / **Wi-Fi** | PIP is at home; the away link is not used. |
| Connection badge | **Away link** | PIP is linked over the internet. Everything works as at home. |
| Away card, *This PC* | *Listening on port 18423* | The PC is ready for PIP's call. |
| Away card, *This PC* | *Waiting at the relay (…)* | Relay mode: the PC is parked at the relay, ready for PIP's call. |
| Away card, *PIP* | *Standing by* | PIP has the address and is on the cable or home Wi-Fi: it does not need to call. *Off* means PIP has no address yet. |
| Away card, *PIP* | *Connected over the internet* | Linked over the internet. |
| Away card, *Last call* | date and time | When PIP last got through. |
| Away card | *Refused: n unauthenticated connections* | Strangers (internet scanners) knocked and were turned away. Normal on a public address; nothing to do. |
| PIP's screen | **OFFLINE**, then linked again | Until the call gets through, PIP keeps working offline (see **7**). |

While PIP is away and *not* connected, the app cannot hear from it, so the card shows what PIP last reported.

**When PIP calls:** only when it has had neither the USB cable nor the home Wi-Fi link to this PC for **10
seconds**. It tries again after 2 seconds, then waits longer each time, up to once a minute. Back at home, plug it
in or let it join the home Wi-Fi: the app switches back by itself.

**Privacy and safety:** everything between PIP and this PC is encrypted with the key PIP shares with this PC alone
(set over the USB cable). Tailscale, your router or the café network cannot read your words, audio or tasks, and
nobody else can control PIP or pretend to be it. Over a slow connection, speech and screen captures may lag a
little. Do firmware updates at home, on the cable or the home Wi-Fi.

**To turn it off:** **Device → Away from home → Turn off**, then stop Funnel (**B**) or remove the port forward (**C**).

## 7. Unplugged (offline) use
PIP keeps counting, lets you finish/cut steps, and rings alarms it already knows about (offline it plays chimes
for a minute; the spoken script needs the PC). The top bar says
**OFFLINE**. Voice needs the PC. When you plug back in, everything you did is synced automatically.
After 15 idle minutes offline PIP rests (sleep screen); press any button to wake it.

## 8. Troubleshooting
- **Screen says OFFLINE while plugged in:** open Pipsphere (tray icon must be running); see section 9 to
  check it and restart it.
- **"Connect PC for Voice":** voice needs the app running and the cable connected.
- **Voice not understood:** speak after the Listening screen appears; check Settings → Speech-to-text = Ready.
- **"AI has left the device":** check Settings → Kimi API key → *Test saved key*, and your internet connection.
- **Weather missing:** Settings → Temperature & weather → pick your city.
- **PIP won't join a saved network away from home:** it must be 2.4 GHz (see the phone-hotspot tip in **6c A**),
  the name and password must be exact (add it again to correct the password), and sign-in-page Wi-Fi does not work.
- **Away from home: PIP stays OFFLINE and the badge never reads *Away link*:**
  1. Is PIP on a saved network? (See the entry above.) Is this PC on, awake (not asleep) and online, with PIP
     Companion running, and does the Away card say *This PC: Listening*?
  2. Tailscale: run `tailscale funnel status` — it must list port 10000 (or yours) forwarding to
     `tcp://localhost:18423`. If not, run the command in **6c B** again. Check that the address in the app matches.
  3. Port forward: the router rule must point to this PC's current address; your public IP may have changed (use a
     dynamic-DNS name); and Windows Firewall must allow Pipsphere on private networks.
  4. *This PC: cannot listen on port 18423* in the card: another program uses that port. Pick another **Local port**
     in the app and use the same number in the Funnel command or port forward.
  5. The Away card's *PIP* line says *Off*: PIP never received the address (it only learns it while connected).
  6. Relay (**6c C2**): the card should say *Waiting at the relay*. *cannot reach the relay … is the relay key the
     same on both sides?* means the key in the app differs from the server's key file. If the PC waits at the relay
     but PIP never gets through, check the router's forward to the server and that the public name points at your
     current public IP.
     Connect PIP at home, press **Turn on** again and check that the line changes to *Standing by*.
- **Logs:** `data/logs/pip.log` (everything) and `data/logs/errors.log` (only problems). Installed app: the `logs`
  folder in `%LOCALAPPDATA%\PIP` (Windows) or `~/Library/Application Support/PIP` (Mac).
  **Restore Waveshare demo firmware:** see README.
- **Mac: "Pipsphere can't be opened because Apple cannot check it":** try to open it once, then click
  **Open Anyway** in **System Settings → Privacy & Security** (needed once, the app isn't signed yet).
- **Mac: recordings are silent:** Pipsphere has no microphone permission. **System Settings → Privacy & Security →
  Microphone** → turn **Pipsphere** on, then quit it (Cmd+Q) and open it again.

## 9. Starting, restarting and checking the host
The **host** is the part of Pipsphere that runs on your PC: it talks to PIP over USB or Wi-Fi, runs Kimi planning, speech
recognition, meetings and alarms, and serves the Companion app at **http://127.0.0.1:18421**. It runs inside the
**Pipsphere** tray app. Pipsphere keeps working on its own while the host is off (see 7), but voice, planning,
meetings and spoken alarms need it.

Terminal commands below are for **PowerShell**, run from the Pipsphere folder (where you cloned or unpacked it). On a Mac,
see **On a Mac** at the end of this section.

### Start it
- **Normal:** double-click **Pipsphere** (Desktop or Start menu). The app window opens and the Pipsphere icon appears
  in the tray. Right-click the icon → **Start with Windows** to have it start every time you log in.
- **Installed app (Pipsphere.exe):** that is all - the commands below are only for running Pipsphere from its source folder
  (shortcut **Pipsphere (dev)**). From a terminal: `& "$env:LOCALAPPDATA\Programs\Pipsphere\Pipsphere.exe"`
  (add `--background` for tray only); stop it with `Stop-Process -Name Pipsphere`. Its logs are in
  `%LOCALAPPDATA%\PIP\logs`. Only one Pipsphere can run at a time: quit the other one first.
- **Shortcuts missing (source folder)?** Recreate them once:
  ```powershell
  .\tools\install_windows.ps1
  ```
- **From a terminal, with the app window:**
  ```powershell
  Start-Process .venv\Scripts\pythonw.exe -ArgumentList '"tools\pip_tray.pyw"'
  ```
- **From a terminal, tray only (no window):** add `--background`. Open the window later from the tray icon
  (**Open Pipsphere**) or by browsing to http://127.0.0.1:18421.
  ```powershell
  Start-Process .venv\Scripts\pythonw.exe -ArgumentList '"tools\pip_tray.pyw"','--background'
  ```

### Stop or restart it
- **Normal:** right-click the tray icon → **Quit Pipsphere**, then open **Pipsphere** again.
- **From a terminal** (e.g. the tray icon is gone but the host still runs):
  ```powershell
  Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" | ? CommandLine -match pip_tray | % { Stop-Process -Id $_.ProcessId }
  ```
  then start it again with one of the commands above.
- Restarting **pauses a running focus timer** (it keeps the time left) — press KEY or Start to carry on.
- **Don't restart during a meeting recording:** what was recorded before the restart is kept and transcribed, but
  audio after it is not captured. If it happens, hold KEY on PIP to end the meeting and start a new one.
- After updating Pipsphere's software, restart once so the new version is used.

### Check that it runs
- Open **http://127.0.0.1:18421** — the Companion app should load. Under the menu in the sidebar it says **Linked · PIP device** when Pipsphere
  is connected (over USB or Wi-Fi).
- PIP's bottom bar shows the link symbol instead of **OFFLINE**.
- **Settings** shows Speech-to-text **Ready** and the Kimi key **active**.
- Logs: `data\logs\pip.log` (everything) and `data\logs\errors.log` (only problems).

### Run it in a console (for troubleshooting)
Shows every log line live. **Quit the tray app first** — only one host may run, because both use port 18421 and
PIP's USB port:
```powershell
.venv\Scripts\python -m uvicorn service.main:create_app --factory --app-dir host --port 18421
```
Press **Ctrl+C** to stop it, then start Pipsphere normally again.

### On a Mac
Commands for **Terminal**, run from the Pipsphere folder.
- **Installed app:** open **Pipsphere** (Launchpad, Spotlight or `open -a Pipsphere`); **Start at login** in its menu bar
  menu starts it at every login. Quit with **Cmd+Q** or **Quit Pipsphere** in the menu bar. From Terminal:
  ```bash
  open -a Pipsphere                      # start (add: --args --background  for the menu bar icon only)
  osascript -e 'quit app "Pipsphere"'    # quit
  ```
  The quit command may print *User cancelled (-128)*: Pipsphere still quits (it closes down itself, a second later).
  Logs: `~/Library/Application Support/PIP/logs`. Only one Pipsphere can run at a time.
- **From the source folder, with the app window:**
  ```bash
  .venv/bin/python tools/pip_tray.pyw
  ```
  Add `--background` for the menu bar icon only. It uses the folder's own `data/` (not the installed app's data).
- **Stop it from Terminal** (the menu bar icon is gone but the host still runs):
  ```bash
  pkill -f pip_tray.pyw            # source folder
  pkill -x Pipsphere                     # installed app
  ```
- **In a console (for troubleshooting):** quit Pipsphere first, then
  ```bash
  .venv/bin/python -m uvicorn service.main:create_app --factory --app-dir host --port 18421
  ```
- **Check that it runs:** the same as above - http://127.0.0.1:18421 loads and **Settings** shows Speech-to-text
  **Ready**.
- **Build the app yourself** (Xcode command line tools, Python 3.11+ in `.venv`, Node.js 20.19+):
  ```bash
  tools/build_mac.sh               # -> build/app/dist/Pipsphere.app and build/app/Pipsphere-<version>.dmg
  ```
  Unsigned (ad-hoc) unless `PIP_SIGN_IDENTITY` names your *Developer ID Application* certificate; notarized when
  `PIP_NOTARY_PROFILE` names a profile made with `xcrun notarytool store-credentials`. `--release` stops with an
  error unless both are set (what a published download needs).
- **Is the board seen over USB?** `ls /dev/cu.usbmodem*` should list it while it is plugged in; Pipsphere finds it by
  itself (only Espressif's USB ID, as on Windows).
