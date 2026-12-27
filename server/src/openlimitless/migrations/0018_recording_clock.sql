-- What the pendant's clock said along a recording's audio, which leaves out the pauses the pendant skipped:
-- [[milliseconds into the audio, milliseconds since 1970]], one at its start and one wherever the clock
-- had moved by something else than what plays. Empty when the pendant did not know the time, and null
-- until the worker has read it from the pages.
ALTER TABLE recording ADD COLUMN clock jsonb;

-- The worker reads it for the recordings there are. Their transcripts stay as they are.
INSERT INTO job (owner_id, kind, payload, dedup_key)
    SELECT DISTINCT owner_id, 'derive_recordings',
        jsonb_build_object('pendant_id', pendant_id::text, 'storage_instance', storage_instance::text),
        pendant_id::text || '/' || storage_instance::text
    FROM recording
    ON CONFLICT DO NOTHING;
