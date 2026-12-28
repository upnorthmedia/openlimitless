-- What the engine heard in each finished part of a recording. A transcript goes when its recording
-- changes, and these stay, so one that grew or whose worker stopped is transcribed from there on.
CREATE TABLE transcribed_part (
    owner_id uuid NOT NULL REFERENCES owner,
    recording_id uuid NOT NULL,
    start_ms bigint NOT NULL,
    end_ms bigint NOT NULL CHECK (end_ms > start_ms),
    -- Covers the pages that hold this part, so a change in them is noticed.
    content_sha256 bytea NOT NULL CHECK (octet_length(content_sha256) = 32),
    engine text NOT NULL,
    model text NOT NULL,
    language text,
    -- [{"text", "start_ms", "end_ms", "words"}] as in segment, but with times from start_ms on.
    segments jsonb NOT NULL,
    PRIMARY KEY (owner_id, recording_id, start_ms),
    FOREIGN KEY (owner_id, recording_id) REFERENCES recording (owner_id, id) ON DELETE CASCADE
);
