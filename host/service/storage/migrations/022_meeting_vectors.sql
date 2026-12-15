-- Search by meaning (ADR-064): one vector per passage of a meeting, made on this PC by the local embedding model
-- named in model. kind turn = a few speaker turns from start_s, kind summary = the meeting's notes.
-- text_hash lets a changed meeting reuse the vectors of passages that did not change. vec = float32, unit length.
CREATE TABLE IF NOT EXISTS meeting_vectors (
    meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    start_s REAL NOT NULL DEFAULT 0,
    model TEXT NOT NULL,
    text_hash TEXT NOT NULL,
    dim INTEGER NOT NULL,
    vec BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS meeting_vectors_meeting ON meeting_vectors(meeting_id, model);
