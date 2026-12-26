-- What someone changed about the server through the API, from which device and when. It is written in the
-- transaction that makes the change, so neither exists without the other.
CREATE TABLE server_change (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    owner_id uuid NOT NULL REFERENCES owner,
    changed_at timestamptz NOT NULL DEFAULT now(),
    -- The device, by the name it had, and what it changed. Neither is a reference: this has to be true
    -- after a restore too, and the restored database may never have known the device or the job.
    device_id uuid NOT NULL,
    device_name text NOT NULL,
    action text NOT NULL CHECK (action IN ('code_made', 'device_revoked', 'job_retried', 'backup_asked')),
    subject_id uuid,
    -- The name of the device that was revoked, or the kind of the job.
    subject text
);
CREATE INDEX server_change_newest ON server_change (owner_id, changed_at DESC, id DESC);

-- When someone asked for a backup. Null again once one has begun.
ALTER TABLE server_state ADD COLUMN backup_asked_at timestamptz;
