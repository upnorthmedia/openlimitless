-- The words an owner wants spelled their way, most important first: an engine may read only the
-- first ones.
CREATE TABLE vocabulary (
    owner_id uuid PRIMARY KEY REFERENCES owner,
    words text[] NOT NULL
);

-- What became of asking for a finished transcript once more. The words it has stay until there
-- are new ones, so its status stays 'ready'. When this is 'failed', error says why.
ALTER TABLE transcript ADD COLUMN again text CHECK (again IN ('queued', 'running', 'failed'));
