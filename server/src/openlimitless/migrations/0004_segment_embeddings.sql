-- What each segment means, as the vector a model gave it. Search by meaning compares these.
CREATE EXTENSION IF NOT EXISTS vector;

ALTER TABLE segment ADD UNIQUE (owner_id, id);

CREATE TABLE segment_embedding (
    owner_id uuid NOT NULL REFERENCES owner,
    segment_id uuid NOT NULL,
    -- Vectors of different models cannot be compared, and may not even be of one length, which is
    -- why the column names none.
    model text NOT NULL,
    embedding halfvec NOT NULL,
    PRIMARY KEY (owner_id, segment_id),
    FOREIGN KEY (owner_id, segment_id) REFERENCES segment (owner_id, id) ON DELETE CASCADE
);
