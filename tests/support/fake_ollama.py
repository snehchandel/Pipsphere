"""TEST DOUBLE ONLY: a tiny local stand-in for Ollama's HTTP API (/api/tags, /api/chat, /api/generate, /api/pull),
so tests exercise the real LocalAI HTTP path without a GPU or a model download. Answers are deterministic:
part notes / a summary / a plain answer, depending on the JSON schema the request asks for.
`down = True` simulates a crashed server (HTTP 500); `models` is what /api/tags lists; models in `no_think`
answer HTTP 400 to the "think" switch like Ollama does for models that don't reason."""
from __future__ import annotations

import json
import re
import threading
import time
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

SUMMARY = {"title": "Budget review", "summary": "The team went over the Q3 budget and agreed next steps.",
           "decisions": [{"said_at": "00:02", "decision": "Present to the client on Friday"}],
           "action_items": [{"said_at": "00:02", "task": "Send the Q3 budget", "owner": "Sam", "due": "Friday"}],
           "topics": ["Q3 budget", "Client deck"], "key_points": ["[00:02] Sam will send the Q3 budget"],
           "outcome": "They agreed to present on Friday."}


def answer(schema: dict[str, Any] | None, user: str) -> dict[str, Any] | str:
    """What a model would return for each step: summary, part notes, commitments scan, check, write-up."""
    if schema is None and user.startswith("## "):  # one meeting read for a question (ask.py READ_PROMPT): its first line
        said = re.search(r"Transcript:\n\[([\d:]+)\] ([^\n]*)", user)
        return f"ANSWERS: yes\n- {said[2]} [{said[1]}]" if said else "none"
    if schema is None:
        return "Sam will send the Q3 budget by Friday [Budget chat @ 00:02]."
    props = set(schema.get("properties", {}))
    if "markdown" in props:  # a voice note tidied (notes/voice.py): a heading and one bullet a sentence
        said = user.split("Voice note as transcribed:\n", 1)[-1].strip()
        sentences = [s for s in re.split(r"(?<=[.!?])\s+", said) if s]
        title = " ".join(sentences[0].split()[:4]).rstrip(".,!?") if sentences else "Note"
        known = re.search(r"Known tags: (.*)", user)
        tags = [] if not known or known.group(1).startswith("(none") else [known.group(1).split(",")[0].strip()]
        return {"title": title, "markdown": f"## {title}\n\n" + "\n".join(f"- {s}" for s in sentences), "tags": tags}
    if props == {"points"}:  # a summary of an uploaded recording (notes/voice.py): its first sentences, or the parts'
        body = user.split("as transcribed:\n", 1)[-1] if "as transcribed:\n" in user else user
        if "Main points of each part" in user:  # merging the parts' points: the first of each, at most seven
            return {"points": [ln[2:] for ln in user.splitlines() if ln.startswith("- ")][:7]}
        return {"points": [s for s in re.split(r"(?<=[.!?])\s+", body.strip()) if s][:2]}
    if "checks" in props:  # keep every candidate, owner as given
        return {"checks": [{"id": int(m.group(1)), "keep": True, "text": "",
                            "owner": (re.search(r"owner: (\w+)", m.group(0)) or [None, None])[1], "due": None}
                           for m in re.finditer(r"Candidate (\d+) \((?:action|decision|change)\):[^\n]*", user)]}
    if props and all(re.fullmatch(r"s\d+", k) for k in props):  # a summary format's sections (templates.py)
        return {k: (["Sam: sent the deck", "Sam: blocked on the budget"] if v.get("type") == "array" else "All good.")
                for k, v in schema["properties"].items()}
    if props == {"decisions", "action_items", "changes"}:  # the careful scan: a change when a field was added
        hit = re.search(r"^\[(\d\d:\d\d)\][^\n]*add(?:ed)? a (\w+) field to the (\w+) data extension", user, re.MULTILINE | re.IGNORECASE)
        changes = [{"said_at": hit.group(1), "area": "data",
                    "change": f"Add a {hit.group(2)} field to the {hit.group(3)} data extension"}] if hit else []
        return {"decisions": [], "action_items": [], "changes": changes}
    if "outcome" in props and "key_points" not in props:
        return {"outcome": SUMMARY["outcome"], "summary": SUMMARY["summary"], "title": SUMMARY["title"]}
    if "summary" not in props:  # notes on one part of a long meeting
        first = next((ln for ln in user.splitlines() if ln.startswith("[")), "")
        return {"key_points": [first[:60]], "decisions": [], "topics": ["Q3 budget"], "changes": [],
                "action_items": [{"said_at": first[1:6], "task": "Send the Q3 budget", "owner": "Sam", "due": None}]}
    return dict(SUMMARY)


# a stand-in for an embedding model: words hashed into 64 dimensions, with a few words that mean the same thing
# sharing one (so "spend" finds "budget" the way a real model would, and nothing finds "zebra")
MEANS = {"spend": "budget", "spending": "budget", "costs": "budget", "cost": "budget", "money": "budget"}
EMBED_SKIP = {"search_document", "search_query", "what", "did", "say", "about", "the", "and", "for", "with", "that",
              "this", "was", "were", "are", "is", "too", "from",
              "meeting"}


def embed(text: str) -> list[float]:
    v = [0.0] * 64
    for w in {MEANS.get(w, w) for w in re.findall(r"[a-z_]+", text.lower()) if len(w) >= 3 and w not in EMBED_SKIP}:
        v[zlib.crc32(w.encode()) % 64] = 1.0  # what a passage is about, not how often a word repeats
    return v


class FakeOllama:
    def __init__(self, models: list[str] | None = None) -> None:
        self.models = models if models is not None else ["gemma4:e4b"]
        self.down = False
        self.no_think: set[str] = set()
        self.deleted: list[str] = []
        self.delay = 0.0
        self.chats: list[dict[str, Any]] = []
        self.unloads = 0
        self.embeds = 0  # texts embedded (/api/embed)
        self.reply: dict[str, Any] | str | None = None  # set: every chat answers this (e.g. a made-up fact)
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a: object) -> None:
                pass

            def _send(self, code: int, obj: object) -> None:
                body = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                if self.path == "/api/tags":
                    return self._send(200, {"models": [{"name": m, "size": 5_200_000_000} for m in fake.models]})
                self._send(404, {"error": "not found"})

            def do_DELETE(self) -> None:
                req = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                if self.path != "/api/delete" or req.get("model") not in fake.models:
                    return self._send(404, {"error": "model not found"})
                fake.models.remove(req["model"])
                fake.deleted.append(req["model"])
                return self._send(200, {})

            def do_POST(self) -> None:
                req = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
                if fake.down:
                    return self._send(500, {"error": "model crashed"})
                if self.path == "/api/generate":
                    fake.unloads += 1
                    return self._send(200, {"done": True})
                if self.path == "/api/pull":
                    lines = [{"status": "pulling manifest"}, {"status": "downloading", "completed": 5, "total": 10},
                             {"status": "success"}]
                    body = "".join(json.dumps(x) + "\n" for x in lines).encode()
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    fake.models.append(req["model"])
                    return None
                if self.path == "/api/embed":
                    if req.get("model") not in fake.models:
                        return self._send(404, {"error": "model not found"})
                    fake.embeds += len(req["input"])
                    return self._send(200, {"embeddings": [embed(t) for t in req["input"]],
                                            "prompt_eval_count": sum(len(t) // 4 for t in req["input"])})
                if self.path != "/api/chat":
                    return self._send(404, {"error": "not found"})
                if "think" in req and req.get("model") in fake.no_think:
                    return self._send(400, {"error": f"\"{req['model']}\" does not support thinking"})
                fake.chats.append(req)
                if fake.delay:
                    time.sleep(fake.delay)
                user = req["messages"][-1]["content"]
                out = fake.reply if fake.reply is not None else answer(req.get("format"), user)
                content = out if isinstance(out, str) else json.dumps(out)
                self._send(200, {"message": {"role": "assistant", "content": content}, "done": True,
                                 "prompt_eval_count": len(user) // 4, "eval_count": len(content) // 4})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
