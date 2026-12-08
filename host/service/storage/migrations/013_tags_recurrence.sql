CREATE TABLE IF NOT EXISTS tags (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL COLLATE NOCASE,
    color TEXT NOT NULL DEFAULT 'neutral',
    created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_tags_name ON tags(name);

CREATE TABLE IF NOT EXISTS item_tags (
    item_kind TEXT NOT NULL,
    item_id TEXT NOT NULL,
    tag_id TEXT NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY (item_kind, item_id, tag_id)
);

ALTER TABLE tasks ADD COLUMN rrule_days TEXT;
ALTER TABLE tasks ADD COLUMN note TEXT;

CREATE TABLE IF NOT EXISTS task_occurrences (
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    occur_date TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (task_id, occur_date)
);
