-- Events made in the app (the calendar's New event, a note's event block). They show beside the events synced
-- from the phone, go to PIP's own calendar on Google or iCloud with the other exported items, and PIP lists them.
-- date is the local day, hhmm "" = all day.
CREATE TABLE IF NOT EXISTS local_events (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    date TEXT NOT NULL,
    hhmm TEXT NOT NULL DEFAULT '',
    duration_min INTEGER NOT NULL DEFAULT 60,
    location TEXT,
    note TEXT,
    source TEXT,
    source_ref TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS local_events_date ON local_events(date);
