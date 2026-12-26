CREATE EXTENSION IF NOT EXISTS vector;

-- A person is someone who was named, or a voice nobody has named yet. A voice without a name
-- belongs to the one transcript it was heard in and goes when that does. A name stays.
ALTER TABLE person
    ALTER COLUMN name DROP NOT NULL,
    -- What they sound like. Its length means nothing: it is the sum of every voice somebody said
    -- was theirs, so each counts the same. Null until the worker has learned it.
    ADD COLUMN voice vector,
    -- What made it. Voices from different models cannot be compared.
    ADD COLUMN voice_model text,
    ADD COLUMN heard_in uuid,
    ADD FOREIGN KEY (owner_id, heard_in) REFERENCES transcript (owner_id, id) ON DELETE CASCADE,
    ADD CHECK ((name IS NULL) = (heard_in IS NOT NULL)),
    ADD CHECK ((voice IS NULL) = (voice_model IS NULL));
-- Naming someone after a person already known means that person.
CREATE UNIQUE INDEX person_name ON person (owner_id, lower(name));
CREATE INDEX person_heard_in ON person (owner_id, heard_in);

-- Which speaker of the recording said it, from 1 in the order they first speak. It outlives the
-- person, so removing one leaves "Speaker 2". Null when too little was heard to tell.
ALTER TABLE segment ADD COLUMN speaker integer CHECK (speaker > 0);
CREATE INDEX segment_person ON segment (owner_id, person_id);

ALTER TABLE transcript ADD COLUMN speakers text NOT NULL DEFAULT 'none'
    CHECK (speakers IN ('none', 'queued', 'ready', 'failed'));

-- Transcripts made before this get their labels too.
UPDATE transcript SET speakers = 'queued' WHERE status = 'ready';
INSERT INTO job (owner_id, kind, payload, dedup_key)
SELECT owner_id, 'label_speakers', jsonb_build_object('recording_id', recording_id), recording_id::text
FROM transcript WHERE speakers = 'queued';
