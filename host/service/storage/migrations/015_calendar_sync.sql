CREATE TABLE IF NOT EXISTS calendar_accounts (
    id TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    label TEXT NOT NULL,
    secret_ref TEXT NOT NULL,
    export_enabled INTEGER NOT NULL DEFAULT 1,
    export_calendar_id TEXT,
    sync_token TEXT,
    last_sync_at TEXT,
    last_error TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS calendar_sources (
    account_id TEXT NOT NULL REFERENCES calendar_accounts(id) ON DELETE CASCADE,
    remote_id TEXT NOT NULL,
    name TEXT NOT NULL,
    selected INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (account_id, remote_id)
);

CREATE TABLE IF NOT EXISTS external_events (
    id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL,
    calendar_id TEXT NOT NULL,
    remote_uid TEXT NOT NULL,
    title TEXT NOT NULL,
    start_utc TEXT NOT NULL,
    end_utc TEXT,
    all_day INTEGER NOT NULL DEFAULT 0,
    etag TEXT,
    updated_at TEXT NOT NULL,
    UNIQUE (account_id, remote_uid)
);

CREATE TABLE IF NOT EXISTS exported_items (
    account_id TEXT NOT NULL,
    local_kind TEXT NOT NULL,
    local_id TEXT NOT NULL,
    remote_id TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    PRIMARY KEY (account_id, local_kind, local_id)
);
