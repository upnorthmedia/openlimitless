-- Whether a recording is part of its owner's day. A TV that played is not, and the day's recap leaves it
-- out. Summaries from before this update count, as they did.
ALTER TABLE summary ADD COLUMN in_day boolean NOT NULL DEFAULT true;
