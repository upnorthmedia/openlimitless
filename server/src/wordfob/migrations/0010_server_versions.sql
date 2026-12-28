-- Which versions of the server have run this database, oldest first. The last one is the one to run
-- again. An older version that finds a database it does not know reads it from here to say which one
-- it needs, so this table keeps its name and its columns.
CREATE TABLE server_version (
    id bigint PRIMARY KEY GENERATED ALWAYS AS IDENTITY,
    -- What to put in OPENLIMITLESS_IMAGE to run it again. Null when it was built from a checkout.
    image text,
    first_started_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

ALTER TABLE backup_run
    -- The version that made the backup, as above.
    ADD COLUMN made_by text,
    -- Set on a backup made just before an upgrade: the highest migration that upgrade applied, so that a
    -- database without it shows the upgrade was undone, and the version that ran the database until
    -- then, if that one noted its name.
    ADD COLUMN upgraded_to integer,
    ADD COLUMN go_back_to text;
