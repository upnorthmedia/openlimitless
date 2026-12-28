-- Where a long recording turns to something else: [{"title", "start_ms"}], in order. Empty when it is
-- short or stays with one thing, and null until the model has been asked, which is also what the
-- summaries from before this update have.
ALTER TABLE summary ADD COLUMN chapters jsonb;
