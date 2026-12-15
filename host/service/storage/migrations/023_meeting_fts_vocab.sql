-- Every word the meeting search index holds, with how many rows hold it (ADR-066): a question word the index does
-- not know (a misspelled name or place) is corrected to the nearest known word before searching.
CREATE VIRTUAL TABLE IF NOT EXISTS meeting_fts_vocab USING fts5vocab(meeting_fts, 'row');
