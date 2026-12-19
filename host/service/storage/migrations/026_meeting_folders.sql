-- Meetings in the folders that notes, tasks and reminders use, and questions kept to one folder (ADR-076)
ALTER TABLE meetings ADD COLUMN folder_id TEXT;
ALTER TABLE chats ADD COLUMN folder_id TEXT;
