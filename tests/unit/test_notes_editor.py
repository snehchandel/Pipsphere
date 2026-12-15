"""Notes as Markdown pages (ADR-054): blocks <-> Markdown, [[links]] and backlinks, pages inside pages, @mentions,
favourites, recently viewed, search, tag suggestions, and the voice-note pipeline (fake Ollama only)."""
from __future__ import annotations

import time
from typing import Any

import pytest
from fastapi.testclient import TestClient
from service.config import Settings
from service.main import create_app
from service.notes import markdown as md
from service.notes.store import NoteStore
from service.notes.tagging import suggest_tags
from service.notes.voice import VoiceNotes, faithful, rules_note, stem
from service.protocol.frames import Activity
from service.speech import spoken_activity
from service.speech.pipeline import ACTIVITIES, VoicePipeline
from service.storage.db import Database
from service.tags import TagRepo

from tests.support.fake_ollama import FakeOllama

PAGE = """# Garden plan

Some **bold**, _italic_, `code` and a [link](https://example.org), see [[Seed list]] and [@Water the beds](pip:task/tsk_1).
A second line of the same paragraph.

- tomatoes
  - cherry
1. dig
2. plant
- [ ] buy compost
- [x] fix the hose

> a quote
> over two lines

> [!tip] water in the morning

---

```py
rows = 4
```

<details><summary>Old notes</summary>

last year's layout

</details>

\\- not a list
"""


def test_markdown_round_trip_keeps_every_block_kind() -> None:
    blocks = md.from_markdown(PAGE)
    kinds = [b["kind"] for b in blocks]
    assert kinds == ["h1", "paragraph", "bullet", "bullet", "numbered", "numbered", "todo", "todo", "quote",
                     "callout", "divider", "code", "toggle", "paragraph"]
    assert blocks[3]["indent"] == 1 and blocks[7]["checked"] is True and blocks[9]["tone"] == "tip"
    assert blocks[11]["lang"] == "py" and blocks[12]["inner"] == "last year's layout"
    assert blocks[13]["body"] == "- not a list"  # a paragraph that looks like a list stays a paragraph
    assert md.to_markdown(blocks) == PAGE
    assert md.links(PAGE) == ["Seed list"]
    assert md.mentions(PAGE) == [("task", "tsk_1", "Water the beds")]
    text = md.plain_text(PAGE)
    assert "Seed list" in text and "**" not in text and "[[" not in text and "pip:task" not in text


def test_blocks_from_the_editor_are_checked() -> None:
    out = md.to_markdown([{"kind": "heading", "body": "Old kind"}, {"kind": "todo", "body": "old to-do"},
                          {"kind": "numbered", "body": "a", "indent": 9}, {"kind": "numbered", "body": "b"},
                          {"kind": "nonsense", "body": "kept as text"}, {"kind": "paragraph", "body": "   "}])
    assert out == "## Old kind\n\n- [ ] old to-do\n      1. a\n1. b\n\nkept as text\n"


def test_links_backlinks_rename_and_nested_pages(manager) -> None:  # type: ignore[no-untyped-def]
    store = NoteStore(manager.db)
    trip = store.create("Trip to Porto")
    packing = store.create("Packing list", parent_id=trip["id"])
    store.update(trip["id"], blocks=[{"kind": "paragraph", "body": "Check [[Packing list]] before Friday."}])
    back = store.get(packing["id"])
    assert back["path"] == [{"id": trip["id"], "title": "Trip to Porto", "icon": "note"}]
    assert back["backlinks"][0]["id"] == trip["id"]
    assert back["backlinks"][0]["context"] == "Check Packing list before Friday."
    assert [c["id"] for c in store.get(trip["id"])["children"]] == [packing["id"]]
    # renaming a page rewrites the links to it, so nothing breaks
    store.update(packing["id"], title="Bags")
    assert "[[Bags]]" in store.get(trip["id"])["body_md"]
    assert store.get(packing["id"])["backlinks"]
    # a page can't go inside itself or one of its own pages
    with pytest.raises(ValueError):
        store.update(trip["id"], parent_id=packing["id"])
    # deleting a parent keeps its pages (one level up)
    assert store.delete(trip["id"])
    assert store.get(packing["id"])["parent_id"] is None


def test_mentions_link_the_task_to_the_page(manager) -> None:  # type: ignore[no-untyped-def]
    tid = manager.tasks.create_task("Water the beds", [{"title": "Fill the can", "duration_min": 5}], "2026-12-08",
                                    "America/Toronto")
    store = NoteStore(manager.db)
    hits = store.mention_candidates("water")
    assert hits and hits[0] == {"kind": "task", "id": tid, "title": "Water the beds", "date": "2026-12-08"}
    note = store.create("Garden", body_md=f"Today: [@Water the beds](pip:task/{tid})\n")
    rows = manager.db.query("SELECT * FROM item_links")
    assert {(r["a_kind"], r["a_id"], r["b_kind"], r["b_id"]) for r in rows} == {("note", note["id"], "task", tid)}


def test_favourites_recent_and_search(manager) -> None:  # type: ignore[no-untyped-def]
    store = NoteStore(manager.db)
    a = store.create("Recipe ideas", body_md="Lentil soup with lemon.\n")
    b = store.create("Bike repairs", body_md="Chain needs oil. Lemon-yellow bell.\n")
    store.update(a["id"], starred=True)
    store.viewed(b["id"])
    assert [n["id"] for n in store.recent()] == [b["id"]]
    assert {n["id"]: n["starred"] for n in store.notes()}[a["id"]] == 1
    hits = store.find("lem")  # word starts match
    assert {h["id"] for h in hits} == {a["id"], b["id"]}
    assert [h["id"] for h in store.find("recipe lemon")] == [a["id"]]  # every word must match
    assert "lemon" in store.find("soup")[0]["snippet"].lower()
    assert store.find("") == [] and store.find('"*') == []


def test_old_block_notes_become_markdown(tmp_path) -> None:  # type: ignore[no-untyped-def]
    db = Database(str(tmp_path / "old.db"))
    with db.tx() as c:
        c.execute("INSERT INTO notes(id, title, icon, cover, starred, created_at, updated_at) "
                  "VALUES ('n1','Old','note','none',0,'2026-12-01T00:00:00Z','2026-12-01T00:00:00Z')")
        c.execute("INSERT INTO note_blocks(id, note_id, position, kind, body) VALUES ('b1','n1',0,'heading','Plan')")
        c.execute("INSERT INTO note_blocks(id, note_id, position, kind, body) VALUES ('b2','n1',1,'task','Call the vet')")
    store = NoteStore(db)
    assert store.get("n1")["body_md"] == "## Plan\n\n- [ ] Call the vet\n"
    assert store.find("vet")[0]["id"] == "n1"


def test_tag_suggestions_cross_reference_tags_notes_and_topics() -> None:
    others = [{"id": "x", "title": "Seed list", "text": "tomatoes basil compost seedlings trays", "tags": ["garden"]},
              {"id": "y", "title": "Taxes", "text": "receipts forms", "tags": ["admin"]}]
    out = suggest_tags("Spring", "Buy compost and seedlings trays for tomatoes. Ask about the Q3 budget. Health check.",
                       ["health", "work"], ["Q3 budget"], others)
    names = [s["name"] for s in out]
    assert names[:3] == ["health", "Q3 budget", "garden"]  # own tag, meeting topic, tag of a similar note
    assert "admin" not in names and out[2]["why"] == 'on "Seed list"'
    assert suggest_tags("Spring", "health", ["health"], [], [], current=["Health"]) == []  # already there


def test_faithfulness_check() -> None:
    said = "Call the plumber about the leak under the sink. It started on Monday, maybe 3 days ago."
    assert faithful(said, "## Plumber\n\n- Call the plumber about the leak under the sink.\n- It started on Monday, "
                          "maybe 3 days ago.")[0]
    assert not faithful(said, "Call the plumber at 555 0100 about the leak.")[0]  # a number nobody said
    assert not faithful(said, "Call the plumber.")[0]  # half of it gone
    # tense and plural fixes are not new words (a real note fell back to rules over "attending" -> "attended")
    spoken = ("I was attending a talk where the speaker was laughing about the claims and he said every prompt "
              "they require is stopping nothing, the companies are mentioning security a lot")
    tidied = ("I attended a talk where the speaker laughed about the claim. He said all the prompts they required "
              "stopped nothing; the company mentions security a lot.")
    assert faithful(spoken, tidied)[0]
    assert not faithful(spoken, "Quantum lattice orchard telescope violin harbour cinnamon glacier.")[0]
    assert stem("attending") == stem("attended") == "attend" and stem("required") == stem("require")
    assert stem("stopped") == stem("stopping") == "stop" and stem("companies") == stem("company")
    assert rules_note("Pick up the parcel. Then the bank. Then lunch. Then home.") == \
        ("Pick up the parcel", "Pick up the parcel. Then the bank. Then lunch.\n\nThen home.\n")


def _voice_notes(db: Database, ollama: FakeOllama | None, mode: str = "local") -> VoiceNotes:
    from service.meetings.local_ai import LocalAI
    ai = LocalAI(ollama.url if ollama else "http://127.0.0.1:9", model="gemma4:e4b")
    return VoiceNotes(NoteStore(db), TagRepo(db), ai, mode=lambda: mode, vocabulary=lambda: ["Okafor"],
                      topics=lambda: ["Q3 budget"])


def test_voice_note_is_tidied_by_the_local_ai_and_keeps_the_raw_words(manager) -> None:  # type: ignore[no-untyped-def]
    ollama = FakeOllama()
    try:
        TagRepo(manager.db).ensure("garden")
        vn = _voice_notes(manager.db, ollama)
        said = "Um so the the garden needs compost. Ask about the Q3 budget too."
        note = vn.make(said)
        assert note["source"] == "pip" and note["icon"] == "mic" and note["raw_transcript"] == said
        assert note["engine"] == "local/gemma4:e4b" and note["title"] == "So the garden needs"
        assert note["body_md"].startswith("## So the garden needs\n\n- So the garden needs compost.")
        assert "Um" not in note["body_md"]  # fillers were taken out before the AI saw it
        # the AI's pick, then a meeting topic, are put on the page as it is saved
        assert [t["name"] for t in note["tags"]] == ["garden", "Q3 budget"]
        assert [t["name"] for t in TagRepo(manager.db).for_items("note", [note["id"]])[note["id"]]] == ["garden", "Q3 budget"]
        sent = ollama.chats[-1]["messages"][-1]["content"]
        assert "Known tags: garden" in sent and "Okafor" in sent
    finally:
        ollama.close()


def test_voice_note_never_keeps_an_invented_fact(manager) -> None:  # type: ignore[no-untyped-def]
    ollama = FakeOllama()
    ollama.reply = {"title": "Dentist", "markdown": "Dentist at 4 pm on the 12th, bring card 4421.", "tags": []}
    try:
        note = _voice_notes(manager.db, ollama).make("Book the dentist next week.")
        assert note["engine"] == "rules" and "never said" in note["engine_note"]
        assert note["body_md"] == "Book the dentist next week.\n"
    finally:
        ollama.close()


@pytest.mark.parametrize("mode", ["off", "local"])
def test_voice_note_without_local_ai_is_cleaned_by_rules(manager, mode) -> None:  # type: ignore[no-untyped-def]
    vn = _voice_notes(manager.db, None, mode)  # "local" points at a closed port: it fails, and stays local
    note = vn.make("Uh remind me, the the okafor file is in the blue folder.")
    assert note["engine"] == "rules" and note["body_md"] == "Remind me, the Okafor file is in the blue folder.\n"
    assert note["engine_note"].startswith("local AI is off" if mode == "off" else "local AI failed")


def test_note_is_an_activity_by_name_and_by_number() -> None:
    assert ACTIVITIES[Activity.NOTE] == "NOTE"
    assert all(ACTIVITIES[a] == a.name for a in Activity)  # the pipeline's names follow the wire enum
    assert spoken_activity.parse("Note: buy stamps and envelopes.") == ("NOTE", "buy stamps and envelopes.")
    assert spoken_activity.parse("Take a note. The gate code changed.") == ("NOTE", "The gate code changed.")
    assert spoken_activity.parse("Notes from today are in the drive.") == (None, "Notes from today are in the drive.")


class _STT:  # test double: what Whisper "hears"
    status = "TEST"

    def __init__(self, raw: str, cleaned: str) -> None:
        self.last_raw, self.cleaned = raw, cleaned

    def transcribe(self, pcm: bytes, sample_rate: int = 16000) -> str:
        return self.cleaned


def _until(pred: Any, t: float = 5.0) -> None:
    end = time.time() + t
    while time.time() < end and not pred():
        time.sleep(0.02)
    assert pred()


@pytest.mark.parametrize(("activity", "heard"), [(7, "The gate code changed."), (5, "Note. The gate code changed.")])
def test_note_activity_saves_a_note_instead_of_planning(manager, activity, heard) -> None:  # type: ignore[no-untyped-def]
    events: list[tuple[str, dict[str, Any]]] = []
    planned: list[str] = []

    def planner():  # type: ignore[no-untyped-def]
        planned.append("asked")
        raise AssertionError("a note is never planned")

    voice = VoicePipeline(manager, _STT("Um, " + heard, heard), planner, lambda k, p: events.append((k, p)))
    made: list[str] = []
    voice.note_hook = lambda raw: (made.append(raw), {"id": "note_1", "title": "Gate code"})[1]
    voice.start(41, activity)
    voice.data(41, bytes(32000))
    voice.end(41, 16000)
    _until(lambda: any(k == "notes_updated" for k, _ in events))
    assert made == ["The gate code changed."] if activity == 5 else made == ["Um, The gate code changed."]
    assert not planned and manager.ack["text"] == "Note saved: Gate code"
    assert ("voice_session_updated", {"status": "NOTE_SAVED", "note_id": "note_1", "title": "Gate code",
                                      "transcript": "The gate code changed.", "engine": ""}) in events


def test_notes_api(tmp_path) -> None:  # type: ignore[no-untyped-def]
    ollama = FakeOllama()
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"),
                 pip_local_ai_url=ollama.url)
    try:
        with TestClient(create_app(s)) as c:
            parent = c.post("/api/v1/notes", json={"title": "Projects"}).json()
            child = c.post("/api/v1/notes", json={"title": "Shed", "parent_id": parent["id"]}).json()
            assert child["path"][0]["id"] == parent["id"]
            r = c.patch(f"/api/v1/notes/{parent['id']}", json={"blocks": [
                {"kind": "h2", "body": "Now"}, {"kind": "todo", "body": "See [[Shed]]", "checked": True}]}).json()
            assert r["body_md"] == "## Now\n\n- [x] See [[Shed]]\n"
            assert c.get(f"/api/v1/notes/{child['id']}").json()["backlinks"][0]["id"] == parent["id"]
            assert c.patch(f"/api/v1/notes/{parent['id']}", json={"parent_id": child["id"]}).status_code == 400
            made = c.post("/api/v1/notes/resolve", json={"title": "Paint colours"}).json()
            assert made["created"] and c.post("/api/v1/notes/resolve", json={"title": "paint colours"}).json() == \
                {"id": made["id"], "title": "Paint colours", "created": False}
            assert c.post(f"/api/v1/notes/{child['id']}/viewed").json() == {"ok": True}
            assert c.get("/api/v1/notes").json()["recent"][0]["id"] == child["id"]
            assert c.get("/api/v1/notes/search", params={"q": "sh"}).json()["results"][0]["id"] == child["id"]
            assert c.put("/api/v1/notes/settings", json={"voice_note_ai": "off"}).json() == {"voice_note_ai": "off"}
            v = c.post("/api/v1/notes/voice", json={"text": "Uh the shed roof leaks near the door."}).json()
            assert v["source"] == "dictation" and v["engine"] == "rules"
            assert v["body_md"] == "The shed roof leaks near the door.\n"
            sugg = c.get(f"/api/v1/notes/{v['id']}/tag-suggestions").json()["suggestions"]
            assert isinstance(sugg, list)
            assert c.get("/api/v1/notes/mention/task/nope").status_code == 404
    finally:
        ollama.close()
