-- Older runs still sort by their recorded start. New runs that would sort before one already made
-- get a separate order key, without changing their real times or file names.
ALTER TABLE backup_run ADD COLUMN ordered_at timestamptz;
