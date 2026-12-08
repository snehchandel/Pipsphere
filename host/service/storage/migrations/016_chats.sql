-- Ask PIP conversations and spoken day readouts, one list for the app's Recent (replaces day_chats.json and the
-- browser-only list). lines_json = [{"who": "you"|"pip", "text": "...", "engine": "local/..."|"kimi"}]
-- deleted = 1 keeps the id so a finished readout is never saved again after the user removed it
CREATE TABLE IF NOT EXISTS chats (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    lines_json TEXT NOT NULL DEFAULT '[]',
    deleted INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_chats_recent ON chats(deleted, updated_at);
