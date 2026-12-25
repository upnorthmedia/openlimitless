-- finished_at is when a backup's file was written. This is when restoring it was tried.
ALTER TABLE backup_run
    ADD COLUMN restore_checked_at timestamptz,
    ADD CHECK ((restore_check_status IS NULL) = (restore_checked_at IS NULL));
