import type { Recording } from "./server.ts";

/** One answer of the server, or several put together. */
export interface Page {
  recordings: Recording[];
  next_before: string | null;
}

/** Puts a new first page in front of the older ones that were loaded before it. */
export function withNewest(old: Page | null, newest: Page): Page {
  const last = newest.recordings.at(-1)?.id;
  const place = old ? old.recordings.findIndex((recording) => recording.id === last) : -1;
  const older = old?.recordings.slice(place + 1) ?? [];
  // Without a recording that both have, there may be some between them that were never loaded.
  if (!old || place < 0 || !older.length) return newest;
  return { recordings: [...newest.recordings, ...older], next_before: old.next_before };
}
