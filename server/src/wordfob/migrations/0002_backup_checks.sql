-- finished_at is when writing the backup's file ended, whether or not that worked. This is when
-- restoring the file was tried.
ALTER TABLE backup_run
    ADD COLUMN restore_checked_at timestamptz,
    ADD CHECK ((restore_check_status IS NULL) = (restore_checked_at IS NULL));
