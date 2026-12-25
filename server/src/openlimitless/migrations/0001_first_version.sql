-- Every table that holds someone's data has owner_id NOT NULL, and a row that belongs to
-- another row names it together with the owner. Postgres then refuses a transcript, segment
-- or page that points at another owner's record.

-- Pendant and storage ids use all 64 bits, which bigint cannot hold. They travel as decimal
-- strings: pass them as strings and select them with ::text.
CREATE DOMAIN uint64 AS numeric(20, 0) CHECK (VALUE BETWEEN 0 AND 18446744073709551615);

CREATE TABLE owner (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    name text NOT NULL
);

CREATE TABLE server_state (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    server_id uuid NOT NULL DEFAULT gen_random_uuid(),
    -- Changes when a backup is restored. Phones then check their pages again instead of
    -- trusting answers the restored database may no longer know about.
    restore_id uuid NOT NULL DEFAULT gen_random_uuid(),
    name text NOT NULL
);

CREATE TABLE device (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    owner_id uuid NOT NULL REFERENCES owner,
    name text NOT NULL,
    platform text NOT NULL,
    -- SHA-256 of the token's text. The token itself is never stored.
    token_hash bytea NOT NULL UNIQUE CHECK (octet_length(token_hash) = 32),
    created_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz,
    revoked_at timestamptz,
    UNIQUE (owner_id, id)
);

CREATE TABLE pairing_code (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    owner_id uuid NOT NULL REFERENCES owner,
    code_hash bytea NOT NULL UNIQUE CHECK (octet_length(code_hash) = 32),
    expires_at timestamptz NOT NULL,
    used_at timestamptz,
    attempts integer NOT NULL DEFAULT 0
);

-- Pages exactly as the pendant sent them: the source everything else is rebuilt from.
-- The hash is in the key because a pendant can send an unfinished copy of a page before the
-- finished one, and both are kept. The upload checks each body against its hash. A CHECK
-- constraint does not, because one damaged page would then stop a whole backup restoring.
CREATE TABLE page (
    owner_id uuid NOT NULL REFERENCES owner,
    pendant_id uint64 NOT NULL,
    storage_instance uint64 NOT NULL,
    page_index bigint NOT NULL CHECK (page_index >= 0),
    sha256 bytea NOT NULL CHECK (octet_length(sha256) = 32),
    body bytea NOT NULL,
    session bigint NOT NULL,
    run bigint NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(),
    received_from uuid,
    -- Null until the worker has read the page.
    started_at_ms bigint,
    packet_count integer,
    encrypted_count integer,
    PRIMARY KEY (owner_id, pendant_id, storage_instance, page_index, sha256),
    FOREIGN KEY (owner_id, received_from) REFERENCES device (owner_id, id)
);

CREATE TABLE recording (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    owner_id uuid NOT NULL REFERENCES owner,
    pendant_id uint64 NOT NULL,
    storage_instance uint64 NOT NULL,
    first_page bigint NOT NULL,
    last_page bigint NOT NULL CHECK (last_page >= first_page),
    -- Null when the pendant did not know the time.
    started_at timestamptz,
    duration_ms bigint NOT NULL,
    has_encrypted_audio boolean NOT NULL,
    -- Covers the pages the recording was made from, so a change in them is noticed.
    content_sha256 bytea NOT NULL CHECK (octet_length(content_sha256) = 32),
    -- Relative to the data folder. Null until the audio file is written.
    audio_path text,
    UNIQUE (owner_id, pendant_id, storage_instance, first_page),
    UNIQUE (owner_id, id)
);
CREATE INDEX recording_newest ON recording (owner_id, started_at DESC NULLS LAST, id DESC);

CREATE TABLE person (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    owner_id uuid NOT NULL REFERENCES owner,
    name text NOT NULL,
    UNIQUE (owner_id, id)
);

CREATE TABLE transcript (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    owner_id uuid NOT NULL REFERENCES owner,
    recording_id uuid NOT NULL,
    content_sha256 bytea NOT NULL CHECK (octet_length(content_sha256) = 32),
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'ready', 'failed')),
    engine text,
    model text,
    language text,
    text text,
    error text,
    UNIQUE (owner_id, id),
    UNIQUE (owner_id, recording_id, content_sha256),
    FOREIGN KEY (owner_id, recording_id) REFERENCES recording (owner_id, id) ON DELETE CASCADE
);

CREATE TABLE segment (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    owner_id uuid NOT NULL REFERENCES owner,
    transcript_id uuid NOT NULL,
    idx integer NOT NULL,
    -- Milliseconds into the recording's audio: its Opus packets in page order, 20 ms each.
    start_ms bigint NOT NULL,
    end_ms bigint NOT NULL CHECK (end_ms >= start_ms),
    text text NOT NULL,
    -- [{"w": word, "s": start_ms, "e": end_ms, "p": probability}]
    words jsonb NOT NULL DEFAULT '[]',
    person_id uuid,
    -- 'simple' does not stem, so it treats every language alike.
    tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple', text)) STORED,
    UNIQUE (transcript_id, idx),
    FOREIGN KEY (owner_id, transcript_id) REFERENCES transcript (owner_id, id) ON DELETE CASCADE,
    FOREIGN KEY (owner_id, person_id) REFERENCES person (owner_id, id) ON DELETE SET NULL (person_id)
);
CREATE INDEX segment_search ON segment USING gin (tsv);

CREATE TABLE job (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    owner_id uuid NOT NULL REFERENCES owner,
    kind text NOT NULL,
    payload jsonb NOT NULL DEFAULT '{}',
    dedup_key text,
    -- superseded: a try failed while the same work was queued again, so the newer job does it.
    status text NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'running', 'done', 'failed', 'superseded')),
    run_at timestamptz NOT NULL DEFAULT now(),
    -- Counted when a try starts, so a job that kills its worker runs out of tries too.
    attempts integer NOT NULL DEFAULT 0,
    max_attempts integer NOT NULL DEFAULT 5,
    locked_by text,
    locked_until timestamptz,
    last_error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    CHECK ((status = 'running') = (locked_by IS NOT NULL AND locked_until IS NOT NULL))
);
CREATE INDEX job_waiting ON job (run_at) WHERE status IN ('queued', 'running');
-- At most one queued and one running job per key. Work that arrives while a job runs is
-- queued behind it, because the running job may already have read past it.
CREATE UNIQUE INDEX job_queued_once ON job (owner_id, kind, dedup_key) WHERE status = 'queued';
CREATE UNIQUE INDEX job_running_once ON job (owner_id, kind, dedup_key) WHERE status = 'running';

-- A backup covers the whole database, so it belongs to the server and not to an owner.
CREATE TABLE backup_run (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    file text,
    bytes bigint,
    status text NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'ok', 'failed')),
    -- Null until a restore of this backup has been tried.
    restore_check_status text CHECK (restore_check_status IN ('passed', 'failed')),
    detail text
);
