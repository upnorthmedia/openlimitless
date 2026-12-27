-- A tool's token can be revoked through the API too, and is then in the record of what was changed.
ALTER TABLE server_change
    DROP CONSTRAINT server_change_action_check,
    ADD CONSTRAINT server_change_action_check
        CHECK (action IN ('code_made', 'device_revoked', 'tool_revoked', 'job_retried', 'backup_asked'));
