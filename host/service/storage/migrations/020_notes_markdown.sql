-- Notes as Markdown (ADR-054): the page text itself, the page it sits inside, when it was last opened, where it
-- came from (app or pip = a voice note from the board) with the words as spoken, and tags the voice-note
-- pipeline suggested. The old note_blocks rows are converted once by notes/store.py and then left alone.
ALTER TABLE notes ADD COLUMN body_md TEXT;
ALTER TABLE notes ADD COLUMN parent_id TEXT;
ALTER TABLE notes ADD COLUMN viewed_at TEXT;
ALTER TABLE notes ADD COLUMN source TEXT;
ALTER TABLE notes ADD COLUMN raw_transcript TEXT;
ALTER TABLE notes ADD COLUMN tag_hints TEXT;
CREATE INDEX IF NOT EXISTS idx_notes_parent ON notes(parent_id);

-- [[links]] between pages, by the target's title (as written, case ignored), rebuilt on every save
CREATE TABLE IF NOT EXISTS note_links (
    src_id TEXT NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
    target TEXT NOT NULL COLLATE NOCASE,
    PRIMARY KEY (src_id, target)
);
CREATE INDEX IF NOT EXISTS idx_note_links_target ON note_links(target);
