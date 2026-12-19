"""Score the local AI's answers about meetings against reference answers (ADR-075).

    .venv\\Scripts\\python tools\\eval_ask.py --tag before [--split dev|held] [--only id,id] [--no-ai] [--repeat 2]

The questions are private (they come from real meetings), so they live in data/eval/questions.json, which git
ignores. One entry: {"id", "split": "dev"|"held"|"fresh"|"final", "kind", "q", "gold": the reference answer, "facts": [regex, ...] a
right answer must state, "wrong": [regex, ...] it must not, "meetings": [ends of the meeting ids that hold it]}.
Tune on "dev" only; the other sets show whether a change helps questions nobody looked at - a set stops counting
once a change was made because of it, then write a new one.

Every run reads the same frozen copy of the database (data/eval/copy.db, made on the first run; --refresh renews
it) and pretends it is the day of the newest meeting. Per question: `read` = the right meetings reached the model,
`seen` = share of the facts that were in its material, `noted` = in the
facts it wrote down meeting by meeting, `said` = share it stated, `wrong` = known mistakes, `cited`.
`seen` high and `said` low is the model or the prompt; `seen` low is the search."""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))

from service.meetings import ask, links
from service.meetings.aliases import Aliases
from service.meetings.local_ai import LocalAI
from service.meetings.store import MeetingRepo
from service.meetings.vectors import VectorIndex
from service.storage.db import Database

EVAL = ROOT / "data" / "eval"


def share(patterns: list[str], text: str) -> float:
    return sum(bool(re.search(p, text, re.IGNORECASE | re.DOTALL)) for p in patterns) / len(patterns) if patterns else 1.0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tag", default="run")
    ap.add_argument("--split", choices=["dev", "held", "fresh", "final"])
    ap.add_argument("--only", default="")
    ap.add_argument("--model", default="")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--no-ai", action="store_true", help="search only: is the answer in the material?")
    ap.add_argument("--rescore", action="store_true", help="score the saved answers of --tag again")
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--show", action="store_true", help="print the answers")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    items: list[dict[str, Any]] = json.loads((EVAL / "questions.json").read_text(encoding="utf-8"))
    for it in items:  # a reference answer its own patterns reject is a broken question
        if share(it["facts"], it["gold"]) < 1 or any(re.search(w, it["gold"], re.IGNORECASE) for w in it["wrong"]):
            print("broken question:", it["id"])
            return 2
    only = {x for x in a.only.split(",") if x}
    items = [i for i in items if (not a.split or i["split"] == a.split) and (not only or i["id"] in only)]
    if a.rescore:
        old = {x["id"]: x["answer"] for x in json.loads((EVAL / f"result_{a.tag}.json").read_text(encoding="utf-8"))}
        for sp in ("dev", "held", "fresh", "final"):
            s = [(share(i["facts"], old[i["id"]]), any(re.search(w, old[i["id"]], re.IGNORECASE) for w in i["wrong"]))
                 for i in items if i["split"] == sp and i["id"] in old]
            if s:
                print(f"== {a.tag} {sp}: {sum(f == 1 and not w for f, w in s)}/{len(s)} complete and right | "
                      f"said {sum(f for f, _ in s) / len(s):.2f} wrong {sum(w for _, w in s)}")
        return 0
    copy = EVAL / "copy.db"
    if a.refresh or not copy.exists():
        src = sqlite3.connect(f"file:{(ROOT / 'data' / 'pip.db').as_posix()}?mode=ro", uri=True)
        dst = sqlite3.connect(copy)
        src.backup(dst)
        src.close()
        dst.close()
    prefs = json.loads((ROOT / "data" / "settings.json").read_text(encoding="utf-8"))
    db = Database(str(copy))
    repo = MeetingRepo(db)
    ai = LocalAI(model=a.model or prefs.get("local_ai_model") or "gemma4:e4b")
    al = Aliases.with_user(prefs.get("search_aliases") or [])
    vi = VectorIndex(db, ai, aliases=lambda: al)
    lk = links.build(repo.all_with_summaries(), prefs.get("vocabulary") or [], [p["name"] for p in repo.profiles()])
    today = max(date.fromisoformat(str(m["started_at"])[:10]) for m in repo.list())
    find: dict[str, Any] = {"aliases": al, "vectors": vi.search, "links": lk, "me": prefs.get("my_name") or ""}
    rows = []
    for it in items * a.repeat:
        seen_user: list[str] = []
        n_ctx = getattr(ask, "ASK_CTX", 8192)

        def llm(system: str, user: str, max_out: int = ask.ANSWER_TOKENS, seen_user: list[str] = seen_user,
                n_ctx: int = n_ctx, **kw: Any) -> str:
            seen_user.append(user)
            return "" if a.no_ai else ai.chat_text(system, user, "eval", max_out=max_out, num_ctx=n_ctx, steady=True, **kw)

        t = time.time()
        out = ask.ask(repo, llm, it["q"], today=today, **find)
        r = ask.retrieve(repo, it["q"], today=today, **find)
        ids = [m["id"] for m in r.meetings]
        ans = out["answer"]
        bad = [w for w in it["wrong"] if re.search(w, ans, re.IGNORECASE)]
        rows.append({"id": it["id"], "split": it["split"], "kind": it["kind"], "q": it["q"], "gold": it["gold"],
                     "answer": ans, "read": share([re.escape(x) for x in it["meetings"]], " ".join(ids)),
                     "seen": share(it["facts"], "\n".join(u.rsplit("Question:", 1)[0] for u in seen_user[:-1] or seen_user)),
                     "said": share(it["facts"], ans), "wrong": bad, "cited": bool(out["sources"]),
                     "noted": share(it["facts"], seen_user[-1].rsplit("Question:", 1)[0]), "calls": len(seen_user), "prompt": seen_user[-1],
                     "missed": [f for f in it["facts"] if not re.search(f, ans, re.IGNORECASE | re.DOTALL)],
                     "tokens": out["prompt_tokens"], "s": round(time.time() - t, 1)})
        x = rows[-1]
        print(f"{x['split']:4} {x['id']:12} read {x['read']:.2f} seen {x['seen']:.2f} noted {x['noted']:.2f} said {x['said']:.2f} "
              f"{'WRONG' if bad else '     '} {x['s']:5.1f}s {'' if a.no_ai else x['missed'] or ''}", flush=True)
        if a.show:
            print("   ", ans.replace("\n", "\n    "))
    for sp in ("dev", "held", "fresh", "final"):
        s = [x for x in rows if x["split"] == sp]
        if s:
            full = sum(x["said"] == 1 and not x["wrong"] for x in s)
            print(f"== {a.tag} {sp}: {full}/{len(s)} complete and right | read {sum(x['read'] for x in s) / len(s):.2f} "
                  f"seen {sum(x['seen'] for x in s) / len(s):.2f} said {sum(x['said'] for x in s) / len(s):.2f} "
                  f"wrong {sum(bool(x['wrong']) for x in s)} | {sum(x['s'] for x in s) / len(s):.1f}s each")
    (EVAL / f"result_{a.tag}.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
