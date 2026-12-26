-- How far into the page its first sound starts and its last one ends. Recordings used to be grouped and
-- dated by when their pages started, which can be minutes before anyone spoke.
ALTER TABLE page ADD COLUMN audio_from_ms integer, ADD COLUMN audio_to_ms integer;

-- The worker reads pages with audio again, and makes their recordings from what it finds.
UPDATE page SET started_at_ms = NULL, packet_count = NULL, encrypted_count = NULL
    WHERE packet_count > 0 OR encrypted_count > 0;
UPDATE page SET audio_from_ms = 0, audio_to_ms = 0 WHERE packet_count = 0;
INSERT INTO job (owner_id, kind, payload, dedup_key)
    SELECT DISTINCT owner_id, 'derive_recordings',
        jsonb_build_object('pendant_id', pendant_id::text, 'storage_instance', storage_instance::text),
        pendant_id::text || '/' || storage_instance::text
    FROM page WHERE packet_count IS NULL
    ON CONFLICT DO NOTHING;
