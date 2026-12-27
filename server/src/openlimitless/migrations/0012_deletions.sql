-- Going back to a version from before this makes these tables too, so that who was removed is still known
-- after the next update. That is why each one may be here already, and people may not be.

-- What someone deleted. It names pages and not a recording, whose id changes when pages regroup, and it
-- holds nothing that was said. A row is kept for good: any phone or backup may still have its pages.
CREATE TABLE IF NOT EXISTS deletion (
    owner_id uuid NOT NULL REFERENCES owner,
    -- Made by the device that asks, so asking twice makes one.
    id uuid NOT NULL,
    pendant_id uint64 NOT NULL,
    storage_instance uint64 NOT NULL,
    first_page bigint NOT NULL CHECK (first_page >= 0),
    last_page bigint NOT NULL CHECK (last_page >= first_page),
    scope text NOT NULL DEFAULT 'all' CHECK (scope IN ('audio', 'all')),
    reason text NOT NULL DEFAULT 'person' CHECK (reason IN ('person', 'limit')),
    asked_at timestamptz NOT NULL DEFAULT now(),
    asked_by uuid,
    -- Until then it can be undone. From then on it cannot, also while the erasing has yet to be done.
    erase_after timestamptz NOT NULL,
    -- When that was noted, at the latest with the first of its pages that went. It is final from then on,
    -- even if the clock is set back and erase_after lies ahead again.
    erasing_since timestamptz,
    erased_at timestamptz,
    -- When the newest backup had begun that there was when the last of the pages went from the database, or
    -- 1970 if there was none. Only that one and those before it can have them. Their audio can take days
    -- longer to erase, and the clock may be set meanwhile, so erased_at does not say which backups those are.
    last_backup timestamptz,
    undone_at timestamptz,
    -- Higher than that of every change the owner's list had before, so a phone can ask for what is new.
    change bigint NOT NULL,
    PRIMARY KEY (owner_id, id),
    FOREIGN KEY (owner_id, asked_by) REFERENCES device (owner_id, id),
    CHECK (last_backup IS NULL OR erasing_since IS NOT NULL),
    CHECK (erased_at IS NULL OR last_backup IS NOT NULL),
    CHECK (undone_at IS NULL OR erasing_since IS NULL)
);
CREATE INDEX IF NOT EXISTS deletion_pages ON deletion (owner_id, pendant_id, storage_instance, first_page)
    WHERE undone_at IS NULL;
CREATE INDEX IF NOT EXISTS deletion_change ON deletion (owner_id, change);

-- People someone removed, without their names, so that no older backup brings them or their voice back.
CREATE TABLE IF NOT EXISTS removed_person (
    owner_id uuid NOT NULL REFERENCES owner,
    person_id uuid NOT NULL,
    removed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (owner_id, person_id)
);

-- The pages a person's voice was learned from, as a list of {pendant_id, storage_instance, first_page,
-- last_page}. Lines can be given to someone else and transcripts made again, so neither says it later.
-- Null when nobody knows, as for a voice from before this.
ALTER TABLE IF EXISTS person ADD COLUMN IF NOT EXISTS voice_from jsonb;

-- When the backup service first saw that no file of this backup is in its folder any more.
ALTER TABLE backup_run ADD COLUMN IF NOT EXISTS removed_at timestamptz;

-- The migrations that a database had had when an upgrade backed it up. They say whether the version that
-- going back leads to knows what was deleted. Null when nobody noted them, and then it does not.
ALTER TABLE backup_run ADD COLUMN IF NOT EXISTS upgraded_from integer[];

-- An older version gets only what is above. It could not work with what follows.

-- What is left of a recording that lost its end begins at the same page as the one it was part of, and
-- that one stays, hidden, until it is erased or brought back.
ALTER TABLE recording DROP CONSTRAINT recording_owner_id_pendant_id_storage_instance_first_page_key,
    ADD UNIQUE (owner_id, pendant_id, storage_instance, first_page, last_page);

-- Until now a recording could lose its end and keep its id. What the engines had heard in all of it stayed,
-- as did names for times it no longer has, and what a job said when it failed could quote any of it.
-- Erasing goes by the pages a recording has, so it would miss that. The names are cut to size, and the
-- rest is made again when it is needed.
DELETE FROM transcribed_part;
DELETE FROM labeled_part;
DELETE FROM said_by USING recording
    WHERE recording.owner_id = said_by.owner_id AND recording.id = recording_id
        AND NOT spans && int8range(0, duration_ms);
UPDATE said_by SET spans = spans * int8multirange(int8range(0, duration_ms)) FROM recording
    WHERE recording.owner_id = said_by.owner_id AND recording.id = recording_id
        AND NOT spans <@ int8range(0, duration_ms);
UPDATE job SET last_error = NULL WHERE last_error IS NOT NULL;
-- A model's refusal could quote a recording that its day no longer has. The worker has these written again.
DELETE FROM recap WHERE status = 'failed';
