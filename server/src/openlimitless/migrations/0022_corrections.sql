-- What the owner corrected, beside what the server had. A transcript is made again when its pages change,
-- and its recording can get another id then. So a correction names neither. It names the page of the
-- pendant's storage and the place in that page's audio, and no later page moves those.
CREATE TABLE correction (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    owner_id uuid NOT NULL REFERENCES owner,
    kind text NOT NULL CHECK (kind IN ('words', 'title')),
    pendant_id uint64 NOT NULL,
    storage_instance uint64 NOT NULL,
    -- For a title, the first page the recording had when either of the two was written. What is left of a
    -- recording can begin with the same page and have another title, so nothing here is unique.
    page_index bigint NOT NULL,
    page_ms integer NOT NULL DEFAULT 0,
    duration_ms integer NOT NULL DEFAULT 0,
    -- For a title, the one the model wrote.
    heard text NOT NULL,
    corrected text NOT NULL,
    -- The words heard right before and after. They tell a moment that is heard differently next time from
    -- one that is no longer there. Empty for a title, and where the recording begins or ends.
    heard_before text NOT NULL DEFAULT '',
    heard_after text NOT NULL DEFAULT '',
    -- Where all of that was heard: the page that heard ends in, and of the word before and the one after the
    -- page that is farthest from it. When a page is deleted, whatever quotes it goes too.
    last_page bigint NOT NULL,
    before_page bigint,
    after_page bigint,
    -- applied: the transcript has the owner's words here because of this row. covered: the engine heard them.
    -- unplaced: the moment was not found, and the owner is told. A title is covered once the owner took it
    -- back while there was no summary. corrected is then the model's title, which is kept nowhere else.
    state text NOT NULL DEFAULT 'applied' CHECK (state IN ('applied', 'covered', 'unplaced')),
    -- For an unplaced one whose words the owner wrote there themselves: the row that has them. While there is
    -- one, the owner is not told.
    held_by uuid,
    UNIQUE (owner_id, id),
    FOREIGN KEY (owner_id, held_by) REFERENCES correction (owner_id, id) ON DELETE SET NULL (held_by)
);
CREATE INDEX correction_place ON correction (owner_id, pendant_id, storage_instance, page_index);

-- What the engine heard in a line the owner corrected, both null in the others. text and words are what
-- everything reads, so they hold the owner's words.
ALTER TABLE segment
    ADD COLUMN heard_text text,
    ADD COLUMN heard_words jsonb,
    ADD CHECK ((heard_text IS NULL) = (heard_words IS NULL));

-- What was corrected while no model was on to write the summary again. The next worker with one does.
ALTER TABLE summary ADD COLUMN is_outdated boolean NOT NULL DEFAULT false;
