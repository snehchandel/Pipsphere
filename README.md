<div align="center">

# Pipsphere

**Private meeting notes and an ADHD-friendly focus planner, running on your own PC.**

Record with what you already have: your PC's microphone (and the other side of a Teams, Zoom or Meet call), a phone
on your Wi-Fi, or the optional PIP desk robot. Pipsphere transcribes it, tells the speakers apart and writes the
notes **on your machine**. No meeting bot joins your calls, and nothing is uploaded.

[![Latest release](https://img.shields.io/github/v/release/snehchandel/Pipsphere?label=download&color=2468e8)](https://github.com/snehchandel/Pipsphere/releases/latest)
![Windows 10/11](https://img.shields.io/badge/Windows-10%20%7C%2011-0078d4)
![Runs locally](https://img.shields.io/badge/AI-runs%20on%20your%20PC-2e7d32)
[![MCP](https://img.shields.io/badge/MCP-ready-6b4fbb)](docs/API.md#6-mcp-ai-assistants)

<img src="docs/images/app/demo.gif" width="900"
     alt="Pipsphere in 15 seconds: start a recording, watch it transcribe, read the meeting note with action items, switch the note format, connect a phone or AI assistant">

<sub>All names and meetings in these images are made up.</sub>

[Download for Windows or Mac](https://github.com/snehchandel/Pipsphere/releases/latest) ·
[User manual](docs/USER_MANUAL.md) · [API & MCP](docs/API.md) · [Contributing](CONTRIBUTING.md)

</div>

---

## Why Pipsphere

- **Bring your own device.** Any microphone on your PC, the PC's own sound for online calls, an iPhone or Android
  phone (no app to install), an audio file, or the PIP board. Whatever records it, your PC does the work.
- **Private by default.** Speech-to-text, speaker detection and summaries run on your PC. Audio never leaves it.
- **Notes you can act on.** An outcome, key points with timestamps, decisions, and an action-item table with owners
  and due dates. Turn an action item into a task or reminder with one click.
- **Open to your own tools.** Every phone, script or AI assistant gets its own key and permissions. Claude and other
  assistants connect over **MCP**, and your own apps use a documented local REST API.
- **Built for brains that wander.** Pipsphere started as PIP, a desk companion for ADHD: a brain dump becomes
  *one* task of small steps, with a timer, alarms and gentle reminders.

## Screenshots

| | |
|---|---|
| ![The meeting review: transcript with speakers on the left, the note with action items on the right](docs/images/app/meetings.png) | ![New recording: this PC's microphone plus what the PC plays, or a phone](docs/images/app/new-recording.png) |
| **Review a meeting.** Transcript and note side by side, a sticky player that follows along, click any line to jump there. | **Record with what you have.** A microphone plus the call audio, kept on separate tracks so speakers stay apart. |
| ![Note formats: PIP standard, daily stand-up, 1:1, project sync, retrospective, client call, brainstorm, lecture](docs/images/app/templates.png) | ![Connections: a phone, an AI assistant, your own app, a webhook](docs/images/app/connections.png) |
| **Note formats.** Eight built in, or write your own. Switch a meeting to another format at any time. | **Connect anything.** Step-by-step wizards for a phone, an AI assistant, your own app or a webhook. |
| ![Today: the step in focus with a timer ring, then today's reminders, alarms and tasks as coloured cards, parked tangents and tomorrow](docs/images/app/today.png) | ![Today in dark mode: the same screen on deep navy](docs/images/app/today-dark.png) |
| **One thing at a time.** The step in focus with its timer, then today as colour-coded cards: tasks, reminders, alarms. | **Light or dark.** Follows Windows, or switch with one click in the Tools rail. |
| ![The meeting graph: meetings, people and topics linked together](docs/images/app/graph.png) | ![A meeting being transcribed on this PC, with its progress](docs/images/app/transcribing.png) |
| **See how meetings connect.** People and topics link meetings, the same links your Obsidian notes get. | **Transcribed on your PC.** Watch the progress; the note follows when it's done. |

<p align="center">
  <img src="docs/images/app/phone.png" width="260" alt="The phone page: record a meeting or send a recording to the PC">
  <br><sub>The phone page: open it from a QR code, record or share a Voice Memos / Recorder file to your PC.</sub>
</p>

## How it works

```mermaid
flowchart LR
  subgraph Record["Record with what you have"]
    MIC["🎙️ PC microphone"]
    CALL["🔊 PC sound<br/>(Teams · Zoom · Meet)"]
    PHONE["📱 iPhone / Android<br/>browser page"]
    FILE["📁 Audio or video file"]
    PIP["🤖 PIP board<br/>(optional)"]
  end
  subgraph PC["Your Windows PC · Pipsphere"]
    STT["Speech-to-text<br/>Parakeet / Whisper"]
    DIA["Speaker detection<br/>+ remembered voices"]
    SUM["Notes & action items<br/>local LLM via Ollama"]
    DB[("Meetings, search,<br/>tasks · SQLite")]
  end
  subgraph Out["Use it anywhere"]
    APP["Pipsphere app"]
    OBS["Obsidian vault"]
    AI["Claude & other<br/>AI assistants (MCP)"]
    API["Your own app<br/>(REST + webhooks)"]
  end
  MIC & CALL --> STT
  PHONE -- "Wi-Fi, HTTPS" --> STT
  FILE --> STT
  PIP -- "USB or Wi-Fi" --> STT
  STT --> DIA --> SUM --> DB
  DB --> APP & OBS
  DB -- "keyed, per-app permissions" --> AI & API
```

Everything inside *Your Windows PC* runs offline once the models are downloaded. The only optional cloud call is
**Kimi** (Moonshot), used for brain-dump planning and, if you choose it, for summaries.

## Quickstart

1. **Download** `PIP-Setup-<version>.exe` from the [latest release](https://github.com/snehchandel/Pipsphere/releases/latest)
   and run it. No administrator rights are needed.
2. Windows may say *"Windows protected your PC"* because the installer isn't code-signed yet. Click
   **More info → Run anyway**.
3. A short first-run setup (about 3 minutes, every step can be skipped) picks your microphone and downloads the
   speech model.
4. Click **New recording**. When you stop, the transcript and the note appear by themselves.

**Optional extras**

| For | Install | Then |
|---|---|---|
| Notes written on your PC | [Ollama](https://ollama.com/download) | The setup downloads the summary model (`gemma4:e4b`, ~3 GB) |
| Fast transcription | An NVIDIA graphics card | *Settings → Voice & speech → GPU speech* (one-time download) |
| Brain-dump planning | A [Kimi (Moonshot)](https://platform.moonshot.ai) API key | *Settings → AI planning* |
| A phone as a recorder | Nothing | *Settings → Connections → A phone*, scan the QR code |
| Claude Desktop / Claude Code | Nothing | *Settings → Connections → An AI assistant* |

**Requirements:** Windows 10 or 11 (64-bit), 8 GB RAM (16 GB recommended), about 3 GB of disk plus ~115 MB per
hour of recordings.

**On a Mac** (preview; macOS 14 or later, Apple silicon):

1. **Download** `PIP-<version>.dmg` from the [latest release](https://github.com/snehchandel/Pipsphere/releases/latest),
   open it and drag **PIP** to **Applications**.
2. The app isn't signed with an Apple Developer ID yet, so macOS blocks it the first time. Try to open PIP once, then
   go to **System Settings → Privacy & Security** and click **Open Anyway**.

Speech runs on the processor, and recording uses the Mac's microphones; to also capture the other side of a call,
route the Mac's sound through a virtual device such as BlackHole. The Mac app doesn't update itself yet and doesn't
include the PIP board's firmware. On an Intel Mac, [build it from source](#build-from-source).

## Features

**Recording**
- This PC's microphone (built-in, USB, headset, Bluetooth) plus what the PC plays, on separate tracks.
- A phone on the same Wi-Fi, from the browser: record live, or share a recording from Voice Memos or Recorder.
- Drag any audio or video file onto the page, or record on the PIP board (no time limit).
- Pause, resume and stop from the app or the tray icon. Choose the folder recordings are kept in.

**Transcripts**
- NVIDIA Parakeet-TDT (default) or Whisper, on the GPU when there is one, the CPU otherwise.
- Speaker detection with neural voiceprints; name a voice once and Pipsphere recognises it next time.
- *Words PIP should know*: names and jargon you use, so they're heard right.
- **Transcribe again** with another model; the names you gave carry over.

**Notes**
- Made on your PC by a local model (Ollama), or by Kimi if you choose. Long meetings are summarised part by part
  ([why not map-reduce](docs/decisions.md)).
- Eight formats (PIP standard, stand-up, 1:1, project sync, retrospective, client call, brainstorm, lecture) or your own.
- Action items with owner and due date, turned into tasks, reminders or calendar items in one click.
- Search every meeting, or **ask a question** across all of them, answered on your PC.
- Copy or export as Markdown, text, subtitles (SRT) or JSON, and write every meeting into an **Obsidian** vault.
- Hand a transcript to another AI (ChatGPT, Claude…) and paste its answer back as the note.

**Focus and planning**
- Brain dump by voice or text → one task of 3–6 small steps, the first a 2-minute starter. Tangents are parked.
- Today, an Outlook-style calendar, alarms (including spoken wake-ups) and reminders that wait for your break.

**Connections** ([API guide](docs/API.md))
- Per-app keys with permissions, revocable at any time.
- MCP server for AI assistants (`/mcp` over HTTP, or `PIP.exe --mcp` over stdio).
- REST + WebSocket API, signed webhooks when a meeting is ready, and an HTTPS home-network listener for phones.
- Away from home: put [Tailscale](https://tailscale.com) on the PC and the phone.

## The PIP board (optional)

<img src="docs/images/pip-on-device.png" width="420" align="right"
     alt="PIP's 400x300 reflective screen: the clock and weather, PIP in its little space station, the Let's Focus board">

Pipsphere began as **PIP**, an ESP32-S3 desk companion with a 400×300 reflective screen, two buttons, a microphone
and a speaker. PIP shows one step at a time with a timer, acts out what you're doing, rings alarms, listens for a
wake word and records meetings. Set up its Wi-Fi from your phone (no app needed) and pair it with a code on its screen.

**You don't need it.** Without a board, Pipsphere hides everything about it. With one, see
[docs/DEVICE.md](docs/DEVICE.md) for the hardware, firmware and how to build it.

<br clear="right">

## Privacy

- **Stays on your PC:** audio, transcripts, notes, tasks and voiceprints (in `%LOCALAPPDATA%\PIP`).
- **Leaves your PC only if you ask:** the text of a brain dump (to Kimi, for planning), a transcript (to Kimi, only if
  you pick Kimi for a summary), your city (to open-meteo.com, for weather).
- **No analytics, no account, no telemetry.** API keys are kept in Windows Credential Manager.
- Phones and apps need their own key. Nothing on your network can reach Pipsphere until you turn that on.

## Build from source

```powershell
git clone https://github.com/snehchandel/Pipsphere.git; cd Pipsphere
python -m venv .venv; .\.venv\Scripts\pip install -r host/requirements.txt
cd host/desktop_ui; npm install; npm run build; cd ../..
.\.venv\Scripts\pythonw.exe tools\pip_tray.pyw
```

On a Mac:

```bash
git clone https://github.com/snehchandel/Pipsphere.git && cd Pipsphere
python3 -m venv .venv && .venv/bin/pip install -r host/requirements-runtime.txt
(cd host/desktop_ui && npm install && npm run build)
.venv/bin/python tools/pip_tray.pyw        # run it, or build the app:
tools/build_mac.sh                         # -> build/app/dist/PIP.app and build/app/PIP-<version>.dmg
```

The app opens at http://127.0.0.1:18421. Python 3.11+ and Node.js 22 are needed. Tests, the simulator, the
installer build and firmware are covered in [CONTRIBUTING.md](CONTRIBUTING.md); the architecture and project rules
are in [AGENTS.md](AGENTS.md); design decisions are in [docs/decisions.md](docs/decisions.md).

## Contributing

**Our big goal:** a Parakeet speech model fine-tuned on recordings from the PIP board's ESP32 microphone, so
transcripts from a desk-distance mic are as accurate as from a headset. Recording kits, training recipes and
evaluations are all welcome: see [the plan](CONTRIBUTING.md#our-big-goal-a-parakeet-fine-tuned-for-pips-microphone).

Bug reports, ideas and pull requests are welcome. Start with [CONTRIBUTING.md](CONTRIBUTING.md) and the issues
labelled [good first issue](https://github.com/snehchandel/Pipsphere/labels/good%20first%20issue).

## Acknowledgements

[faster-whisper](https://github.com/SYSTRAN/faster-whisper), [NVIDIA Parakeet](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3)
via [onnx-asr](https://github.com/istupakov/onnx-asr), [3D-Speaker CAM++](https://github.com/modelscope/3D-Speaker),
[Piper](https://github.com/rhasspy/piper), [Ollama](https://ollama.com), [FastAPI](https://fastapi.tiangolo.com),
[React](https://react.dev), [ESP-IDF](https://github.com/espressif/esp-idf) and ESP-SR.
