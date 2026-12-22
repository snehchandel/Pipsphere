# Contributing to Pipsphere

Thanks for helping. This page gets you from a fresh clone to a running app and a passing test suite, and shows
where to plug in a new speech-to-text engine or a new AI model for summaries.

Before a bigger change, read [AGENTS.md](AGENTS.md): it maps the code and lists the few rules that must not be broken
(no secrets in logs, Kimi stays the only *planner*, every protocol frame has a test, and so on). Design decisions
live in [docs/decisions.md](docs/decisions.md) as numbered ADRs; add one when you change how something works.

## Our big goal: a Parakeet fine-tuned for PIP's microphone

Pipsphere transcribes meetings with **NVIDIA Parakeet-TDT-0.6B v3**. It beat Whisper and Qwen3-ASR in our tests
(34.8 % word error rate on AMI's far-field meetings, against Whisper's 46.3 %; see ADR-039 in
[docs/decisions.md](docs/decisions.md)). But a far-field room is still where it struggles most, and that is exactly
where the **PIP board** listens from: an ESP32-S3 with an ES7210 microphone, 16 kHz mono, sitting on a desk an arm's
length or more from the people talking.

We want **our own fine-tuned Parakeet**, trained on recordings made with the ESP32 board's microphone, so that
transcripts from PIP are as accurate as from a headset. This is the contribution we'd value most.

**Already in place**
- Every correction a user makes keeps what the model first heard (`meeting_segments.raw_text`), so corrected
  meetings become pairs of *audio + what the model heard + what was really said*.
- Each meeting records which model transcribed it (`meetings.speech_model`).
- `PIP_PARAKEET_DIR` points Pipsphere at a fine-tuned ONNX export, which is then used for every meeting instead of
  the stock model (`host/service/speech/parakeet.py`).

**What's needed** (any one of these is a welcome pull request)
1. **A recording kit.** A script that records a set of sentences on the PIP board (read aloud, at desk distance,
   several voices and rooms) and saves audio + text in NeMo's manifest format.
2. **An export from corrected meetings.** Turn a user's own corrected meetings into the same manifest, cut at line
   boundaries. Strictly opt-in, run locally; the data never leaves the user's PC unless they choose to share it.
3. **A training recipe.** Fine-tune `nvidia/parakeet-tdt-0.6b-v3` with NVIDIA NeMo (the ONNX files can't be
   trained), ideally on a single 8-12 GB GPU (frozen encoder layers or adapters), then export to the
   [onnx-asr](https://github.com/istupakov/onnx-asr) layout.
4. **An evaluation.** Word error rate on held-out PIP-board recordings *and* on AMI, before and after, so the model
   gets better at our microphone without getting worse everywhere else.

**Privacy rules for speech data:** never commit recordings or transcripts of real meetings. Only use speech from
people who agreed to it, and say how it was collected. Parakeet-TDT-0.6B v3 is released under CC-BY-4.0; a
fine-tuned model must credit NVIDIA.

Discussion and progress: [issue #6](https://github.com/snehchandel/Pipsphere/issues/6).

## 1. Run it in dev mode (Windows, PowerShell)

Needs **Python 3.11+**, **Node.js 22** and Git. No board is needed.

```powershell
git clone https://github.com/snehchandel/Pipsphere.git; cd Pipsphere
python -m venv .venv; .\.venv\Scripts\pip install -r host/requirements.txt
cd host/desktop_ui; npm install; npm run build; cd ../..
```

Turn on the repository's git hooks once per clone. Before every commit and push they check for personal data (see
section 3):

```powershell
git config core.hooksPath .githooks
```

Start the host service with a console (auto-reload while you edit Python):

```powershell
$env:PIP_TRANSPORT="none"; .\.venv\Scripts\python -m uvicorn service.main:create_app --factory --app-dir host --port 18421 --reload
```

Open http://127.0.0.1:18421. For the React app with hot reload, run `npm run dev` in `host/desktop_ui` as well and open
http://127.0.0.1:18423; it proxies the API to port 18421. The desktop window and tray icon come from `tools/pip_tray.pyw`.

Your data goes to `data/` in the repository (gitignored). Set `PIP_DATA_DIR` to keep a separate folder for
experiments. Optional: [Ollama](https://ollama.com) for local summaries (`ollama pull gemma4:e4b`), and
`pip install -r host/requirements-gpu.txt` for transcription on an NVIDIA GPU.

**No board, but want the device screens?** Build the simulator (it runs the same C code as the firmware):

```powershell
.\.venv\Scripts\cmake -S firmware -B build/host -G Ninja -DPIP_HOST_BUILD=ON -DCMAKE_TOOLCHAIN_FILE=tools/host-toolchain.cmake; .\.venv\Scripts\cmake --build build/host
.\.venv\Scripts\python tools/launch_desktop.py --sim
```

Firmware itself needs ESP-IDF 5.5.5; see [docs/DEVICE.md](docs/DEVICE.md).

## 2. Check your change

| Command | Checks |
|---|---|
| `.venv\Scripts\python -m pytest tests -q` | host service, meetings, API, MCP, planner (uses local fakes, never the real Kimi or Ollama) |
| `.venv\Scripts\python -m ruff check host/service tests` | Python style |
| `cd host/desktop_ui; npx tsc --noEmit -p tsconfig.app.json; npx eslint src` | TypeScript and React rules |
| `.venv\Scripts\python tools\verify_desktop_ui.py` | Playwright end-to-end run through every view |
| `.venv\Scripts\python tools\check_guardrails.py --skip-builds` | no mocks in production code, no secrets, protocol tests |
| `ctest --test-dir build/host` | the portable C core (only if you touched `firmware/`) |

If you changed how the app looks, refresh the README images with `.venv\Scripts\python tools\make_screenshots.py`.
It uses made-up demo data on a throw-away folder.

## 3. Pull requests

- **Licence:** Pipsphere is under the [PolyForm Shield License 1.0.0](LICENSE). You keep the copyright to your work. By opening a pull
  request you confirm that you wrote it (or may share it), and you give the project's owner (snehchandel) a permanent,
  worldwide, free licence to use, change, share, sublicense and sell it as part of Pipsphere, under this licence or any other,
  including paid and hosted versions.
- Keep it generic: prompts, defaults and examples must suit a teacher or a lawyer as well as an office team. No built-in
  jargon of one trade; users add their own words in Settings.
- One topic per pull request, with a short description of *what* and *why*, and how you tested it.
- Tests for new behaviour. Test doubles belong in `tests/support/`, never in `host/service/`.
- Keep user-facing text short and plain; the app is written for people who are easily overwhelmed.
- **Never** put personal data in the repository: no real recordings, transcripts, names, device captures, MAC
  addresses or network names. Use fictional examples (Alex, Sam, Priya, Northwind…).
- The **personal data check** (`tools/check_private.py`, run by the `.githooks` pre-commit and pre-push hooks) blocks
  added lines that contain names of people from your meetings, 6+ words you said in a meeting or voice command, your
  task/meeting titles, PIP's Wi-Fi name and IP, your weather town, your PC's user folder, e-mail and MAC addresses,
  and key-like strings; plus recordings, databases and images outside the simulator folders. It reads the lists
  from your own `data/` folder at run time and never stores them. A line that is really fine can carry
  `private-ok`; an image you have checked: `$env:PIP_IMAGES_REVIEWED="1"` for that commit. Audit the whole tree with
  `.venv\Scripts\python tools\check_private.py --all`.
- Database changes: add a new numbered file in `host/service/storage/migrations/`; never edit an applied one.

## 4. Adding a speech-to-text engine

Meeting transcription goes through one small interface. The engines today are
[`speech/parakeet.py`](host/service/speech/parakeet.py) (`ParakeetSTT`, default) and
[`speech/stt.py`](host/service/speech/stt.py) (`SpeechToText`, faster-whisper).

1. Write a class with:
   ```python
   model_name: str                 # shown in the app and saved with each meeting
   vocabulary: list[str]           # the user's "Words PIP should know"; use them as hints if you can
   def transcribe_segments(self, audio: np.ndarray, on_segment=None) -> list[tuple[float, float, str]]:
       """16 kHz mono float32 in; (start_s, end_s, text) out. Call on_segment(progress_0_to_1) as you go."""
   ```
   Load the model lazily (first call), and keep downloads in the data folder (`service/paths.py`), never next to
   the code.
2. Give it a name in `SPEECH_MODELS` and construct it in `MeetingService._make_stt()`
   ([`meetings/service.py`](host/service/meetings/service.py)). The Settings page and *Transcribe again* list it
   automatically.
3. If it needs a new package, add it to `host/requirements.txt` **and** `host/requirements-runtime.txt` (what the
   installer bundles), and check `tools/pip.spec` for lazily imported modules.
4. Test it on short real speech: `tests/unit/test_meetings.py` shows how Piper-synthesised voices are used as input.
   Report word error rate on a public set (we use AMI) rather than on your own meetings.

## 5. Adding an AI model for summaries

Summaries are written by anything that implements `JsonLLM`
([`meetings/summarize.py`](host/service/meetings/summarize.py)):

```python
def chat_json(self, system: str, user: str, schema: dict, purpose: str,
              max_out: int = 1200, num_ctx: int = 8192, think: bool = False) -> dict: ...
```

It must return a dict that matches `schema` (a JSON schema), or raise. The local client
[`meetings/local_ai.py`](host/service/meetings/local_ai.py) (`LocalAI`, Ollama) is the reference: it asks for
structured output, retries once on bad JSON and reports token usage to the cost meter.

- **Another local model through Ollama:** no code needed. Add it to the catalog in
  [`meetings/models.py`](host/service/meetings/models.py) (size, RAM/VRAM need, context) so the app can recommend it.
- **Another local server** (llama.cpp, LM Studio, vLLM…): an OpenAI-compatible `chat_json` wrapper, wired in
  `Services` ([`services.py`](host/service/services.py)) next to `LocalAI`, plus an option for the
  `meeting_summary` preference.
- **A cloud model:** same idea, but it must be opt-in, show its cost in the AI usage meter and never be used as a
  silent fallback when the local model fails (ADR-031).

Compare against the current default on the same meetings before proposing a new default: ADR-041 shows how
`gemma4:e4b` was chosen.

Note: *planning* a brain dump is separate and always uses Kimi (ADR-013).

## 6. Reporting bugs

Open an issue with what you did, what you expected and what happened. **Settings → General → Export a report**
saves a JSON file of settings and recent logs (never transcripts or keys). Look through it before attaching it:
log lines can contain meeting titles.

Security problems: please don't open a public issue. Use GitHub's *Report a vulnerability* on the Security tab.
