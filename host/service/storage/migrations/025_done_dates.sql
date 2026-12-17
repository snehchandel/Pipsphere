-- When a task or reminder was finished, for the Plan tab's added-vs-finished chart (ADR-072)
ALTER TABLE tasks ADD COLUMN completed_at TEXT;
ALTER TABLE reminders ADD COLUMN done_at TEXT;
UPDATE tasks SET completed_at = updated_at WHERE status = 'COMPLETED';
