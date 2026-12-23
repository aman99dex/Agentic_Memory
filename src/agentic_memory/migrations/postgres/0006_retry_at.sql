-- 0006: when a failed turn may be tried again (ADR 0024). NULL: now.
ALTER TABLE turns ADD COLUMN retry_at timestamptz;
