-- A colour for each folder (Notes sidebar: the folder icon takes it), and one-time flags the app keeps
-- (the Tutorial folder is written once, so deleting it is final).
ALTER TABLE note_folders ADD COLUMN color TEXT;
CREATE TABLE IF NOT EXISTS app_flags (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    set_at TEXT NOT NULL
);
