# Third-party notices

Pipsphere's own code is under the [PolyForm Shield License 1.0.0](LICENSE). It is built with the software
below, which stays under its own licences; nothing in Pipsphere's licence limits the rights those give you. The licence
texts are in each package (`*.dist-info`) and at the linked projects.

| Component | Licence |
|---|---|
| [phonemizer](https://github.com/bootphon/phonemizer): optional Kokoro voice, only when you install it yourself from source | GPL-3.0-or-later |
| [pystray](https://github.com/moses-palmer/pystray): tray and menu bar icon | LGPL-3.0 |
| [PyInstaller](https://pyinstaller.org) bootloader | GPL-2.0-or-later with an exception for bundled apps |
| [FastAPI](https://fastapi.tiangolo.com), [Pydantic](https://pydantic.dev), [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk), [keyring](https://github.com/jaraco/keyring), [tzlocal](https://github.com/regebro/tzlocal), [truststore](https://github.com/sethmlarson/truststore), [pythonnet](https://github.com/pythonnet/pythonnet) | MIT |
| [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [CTranslate2](https://github.com/OpenNMT/CTranslate2), [ONNX Runtime](https://onnxruntime.ai), [onnx-asr](https://github.com/istupakov/onnx-asr) | MIT |
| [Uvicorn](https://www.uvicorn.org), [HTTPX](https://www.python-httpx.org), [NumPy](https://numpy.org), [PyAV](https://github.com/PyAV-Org/PyAV), [pywebview](https://pywebview.flowrl.com), [pySerial](https://github.com/pyserial/pyserial), [SoundCard](https://github.com/bastibe/SoundCard), [websockets](https://websockets.readthedocs.io) | BSD |
| [FFmpeg](https://ffmpeg.org) libraries inside PyAV | LGPL-2.1-or-later / GPL, as built by PyAV |
| [cryptography](https://cryptography.io) | Apache-2.0 or BSD-3-Clause |
| [python-dateutil](https://github.com/dateutil/dateutil) | Apache-2.0 / BSD-3-Clause |
| [Pillow](https://python-pillow.github.io) | MIT-CMU |
| [React](https://react.dev), [Vite](https://vite.dev), [Tailwind CSS](https://tailwindcss.com), [Radix UI](https://www.radix-ui.com) | MIT |
| [Lucide](https://lucide.dev) icons | ISC |
| [ESP-IDF](https://github.com/espressif/esp-idf) (firmware) | Apache-2.0 |
| [ESP-SR](https://github.com/espressif/esp-sr) (wake word, firmware) | Espressif licence, for Espressif chips only |
| [QR Code generator](https://www.nayuki.io/page/qr-code-generator-library) (firmware) | MIT |

**Downloaded on first use, not included:** NVIDIA [Parakeet-TDT-0.6B v3](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3)
(CC-BY-4.0), Whisper models (MIT), [3D-Speaker CAM++](https://github.com/modelscope/3D-Speaker) (Apache-2.0), Kokoro-82M
(Apache-2.0), NVIDIA CUDA libraries (NVIDIA's licence), and the models you
pull with Ollama.

**The optional voice is a separate program.** [Piper](https://github.com/OHF-Voice/piper1-gpl) (`piper-tts` 1.8.0, with
espeak-ng) is GPL-3.0-or-later and not part of Pipsphere. If you click *Add a voice*, Pipsphere downloads the unmodified
release from [PyPI](https://pypi.org/project/piper-tts/1.8.0/) (its source code is there too) into your data folder and starts it as its own
process. You have every right the GPL gives you to it. The voice that comes with it, *ljspeech*, is trained on the public-domain
[LJ Speech](https://keithito.com/LJ-Speech-Dataset/) recordings.
