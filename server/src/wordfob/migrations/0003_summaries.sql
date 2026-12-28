-- What the model wrote about one transcript. It goes when the transcript does, so a summary never
-- stands beside other words than it was made from. No row means nobody has chosen a model.
CREATE TABLE summary (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    owner_id uuid NOT NULL REFERENCES owner,
    transcript_id uuid NOT NULL,
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'ready', 'failed')),
    -- Both stay null when nothing was said.
    title text,
    summary text,
    -- [{"text", "start_ms", "end_ms"}], with the times of the words it came from.
    action_items jsonb NOT NULL DEFAULT '[]',
    provider text,
    model text,
    -- Why the last try did not work.
    error text,
    UNIQUE (owner_id, transcript_id),
    FOREIGN KEY (owner_id, transcript_id) REFERENCES transcript (owner_id, id) ON DELETE CASCADE
);

CREATE TABLE recap (
    owner_id uuid NOT NULL REFERENCES owner,
    -- In the time zone the server is set to.
    day date NOT NULL,
    status text NOT NULL CHECK (status IN ('ready', 'failed')),
    text text,
    -- The summaries it was made from, in order of id. When the day has others, it is out of date.
    summary_ids uuid[] NOT NULL,
    provider text,
    model text,
    error text,
    PRIMARY KEY (owner_id, day)
);
