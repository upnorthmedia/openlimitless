-- Who said single lines, by what the owner said of only those. said_by names a whole speaker, and the voice with
-- it. This says nothing about a voice, so it is kept apart and goes over whatever the server hears.
CREATE TABLE line_said_by (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    owner_id uuid NOT NULL REFERENCES owner,
    recording_id uuid NOT NULL,
    -- Null when the owner took a name off and gave no other. Also once the person is removed, because the
    -- speaker the line was taken from still didn't say it.
    person_id uuid,
    -- Milliseconds into the recording's audio, which are in no other row of this or of said_by.
    spans int8multirange NOT NULL CHECK (NOT isempty(spans)),
    UNIQUE (owner_id, id),
    FOREIGN KEY (owner_id, recording_id) REFERENCES recording (owner_id, id) ON DELETE CASCADE,
    FOREIGN KEY (owner_id, person_id) REFERENCES person (owner_id, id) ON DELETE SET NULL (person_id)
);
CREATE INDEX line_said_by_recording ON line_said_by (owner_id, recording_id);
CREATE INDEX line_said_by_person ON line_said_by (owner_id, person_id);

-- What stood between a line and the one before it, where new words were cut in two for the names from the last
-- transcript. The next labels put them together first, because the speaker may not change there any more. Null
-- for a line of its own.
ALTER TABLE segment ADD COLUMN gap text;
