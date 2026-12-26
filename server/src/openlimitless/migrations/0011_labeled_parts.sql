-- Who the server heard in each finished part of a recording. A transcript goes when its recording
-- changes, and these stay, so one that grew or whose worker stopped is listened to from there on.
CREATE TABLE labeled_part (
    owner_id uuid NOT NULL REFERENCES owner,
    recording_id uuid NOT NULL,
    start_ms bigint NOT NULL,
    end_ms bigint NOT NULL CHECK (end_ms > start_ms),
    -- Covers the pages that hold this part, so a change in them is noticed.
    content_sha256 bytea NOT NULL CHECK (octet_length(content_sha256) = 32),
    voice_model text NOT NULL,
    -- [[start_ms, end_ms, voice]] with times from start_ms on, and voices counted from 0 in this part.
    turns jsonb NOT NULL,
    -- What each of those voices sounds like, one after another, as little-endian 32-bit floats.
    voices bytea NOT NULL,
    PRIMARY KEY (owner_id, recording_id, start_ms),
    FOREIGN KEY (owner_id, recording_id) REFERENCES recording (owner_id, id) ON DELETE CASCADE
);

-- When each person speaks in a recording, by what somebody said. Its speakers are numbered and
-- compared again whenever it grows, and this keeps a name on the voice it was given to.
CREATE TABLE said_by (
    owner_id uuid NOT NULL REFERENCES owner,
    recording_id uuid NOT NULL,
    person_id uuid NOT NULL,
    -- Milliseconds into the recording's audio. No two people have the same ones.
    spans int8multirange NOT NULL CHECK (NOT isempty(spans)),
    PRIMARY KEY (owner_id, recording_id, person_id),
    FOREIGN KEY (owner_id, recording_id) REFERENCES recording (owner_id, id) ON DELETE CASCADE,
    FOREIGN KEY (owner_id, person_id) REFERENCES person (owner_id, id) ON DELETE CASCADE
);
CREATE INDEX said_by_person ON said_by (owner_id, person_id);
