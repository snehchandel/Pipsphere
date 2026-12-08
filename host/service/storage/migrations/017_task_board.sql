-- Tasks as a board and a library: where a task came from (manual, voice, meeting, note, reminder) and which
-- meeting or note, the board column the user put it in (todo or doing, done = COMPLETED), and a folder.
-- Folders are the note folders, shared by notes, tasks and reminders.
ALTER TABLE tasks ADD COLUMN source TEXT;
ALTER TABLE tasks ADD COLUMN source_ref TEXT;
ALTER TABLE tasks ADD COLUMN board TEXT;
ALTER TABLE tasks ADD COLUMN folder_id TEXT;
ALTER TABLE reminders ADD COLUMN folder_id TEXT;

-- Links the user makes between items (a task and a note), kept both ways by the app
CREATE TABLE IF NOT EXISTS item_links (
    a_kind TEXT NOT NULL,
    a_id TEXT NOT NULL,
    b_kind TEXT NOT NULL,
    b_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (a_kind, a_id, b_kind, b_id)
);
CREATE INDEX IF NOT EXISTS idx_item_links_b ON item_links(b_kind, b_id);
