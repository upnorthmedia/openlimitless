-- A recording has one transcript, whose words stay until new ones take their place: when the recording grows,
-- and when somebody asks for its words again. text is null until there are any. status says how the work on the
-- next ones goes, and is ready when nothing is to be done. content_sha256 is of the pages the words were made
-- from. Those are always the ones the recording begins with, so every word keeps its time.
DELETE FROM transcript USING recording
WHERE recording.owner_id = transcript.owner_id AND recording.id = recording_id
    AND recording.content_sha256 <> transcript.content_sha256;
UPDATE transcript SET text = '' WHERE status = 'ready' AND text IS NULL;
UPDATE transcript SET status = again WHERE status = 'ready' AND again IS NOT NULL;
ALTER TABLE transcript
    DROP COLUMN again,
    ADD CHECK (status <> 'ready' OR text IS NOT NULL),
    DROP CONSTRAINT transcript_owner_id_recording_id_content_sha256_key,
    ADD UNIQUE (owner_id, recording_id);

-- The job that made a transcript again is the one that makes the first now. It still waits until the recaps
-- are done.
DELETE FROM job WHERE kind = 'transcribe_again' AND status = 'queued' AND EXISTS (
    SELECT FROM job AS first WHERE first.owner_id = job.owner_id AND first.kind = 'transcribe'
        AND first.dedup_key = job.dedup_key AND first.status = 'queued');
UPDATE job SET kind = 'transcribe', payload = payload || '{"after": "recap"}' WHERE kind = 'transcribe_again';
