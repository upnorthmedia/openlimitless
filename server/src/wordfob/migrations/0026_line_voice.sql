-- Which voice says a line, from an engine that tells the voices it hears apart. The numbers start again in every
-- part of a recording that the engine heard, and two of them can be one person. The labels go by them, and don't
-- listen for who speaks when again. Null from every other engine.
ALTER TABLE segment ADD COLUMN voice integer;
