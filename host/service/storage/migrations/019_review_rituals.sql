-- Review rituals (review/): the end-of-day shutdown (period = the day, YYYY-MM-DD) and the weekly review
-- (period = that week's Monday). data_json keeps what the user wrote: where they left off, the first thing for
-- tomorrow, the week's intentions. One row per ritual and period, saved again when it is redone.
CREATE TABLE IF NOT EXISTS rituals (
    kind TEXT NOT NULL CHECK(kind IN ('shutdown','weekly')),
    period TEXT NOT NULL,
    data_json TEXT NOT NULL DEFAULT '{}',
    done_at TEXT NOT NULL,
    PRIMARY KEY (kind, period)
);
