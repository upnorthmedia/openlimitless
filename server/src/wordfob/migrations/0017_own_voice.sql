ALTER TABLE person ADD COLUMN is_self boolean NOT NULL DEFAULT false
    CHECK (NOT is_self OR name IS NOT NULL);
CREATE UNIQUE INDEX person_self ON person (owner_id) WHERE is_self;
