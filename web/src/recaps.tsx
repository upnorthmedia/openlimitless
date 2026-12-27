import { useEffect, useMemo, useState } from "preact/hooks";
import { Icon } from "./icon.tsx";
import { Link } from "./link.tsx";
import { type Recap, type Recording, useAnswer, useEvery } from "./server.ts";
import { NotWritten } from "./summary.tsx";
import { counted, nameOf, whenSaid } from "./text.ts";

interface Days {
  /** Newest first. */
  recaps: Recap[];
  next_before: string | null;
}

/**
 * The recaps, by the newest recording that each one tells of. A day of the server can end at another hour
 * than a day of the reader, and this way a recap is always beside the recordings it is about.
 */
export type Recaps = Map<string, Recap[]>;

/** The recaps of the days that are listed, however far down the list has been loaded. */
export function useRecaps(recordings: Recording[] | null): Recaps {
  const [days, setDays] = useState<Days | null>(null);
  // Only the days that can still change are asked for again and again.
  const [newest, askAgain] = useAnswer<Days>("/v1/recaps?limit=7");
  useEvery(30, askAgain);
  useEffect(() => {
    if (newest.state === "ready") setDays((old) => withNewest(old, newest.value));
  }, [newest]);

  const oldestListed = recordings?.findLast(({ started_at }) => started_at)?.started_at;
  const oldestTold = days?.recaps.at(-1)?.recordings[0]?.started_at;
  const isMissingSome = days?.next_before && oldestListed && oldestTold && oldestListed < oldestTold;
  const [older] = useAnswer<Days>(isMissingSome ? `/v1/recaps?before=${days.next_before}` : null);
  useEffect(() => {
    if (older.state === "ready") setDays((old) => old && withOlder(old, older.value));
  }, [older]);

  return useMemo(() => Map.groupBy(days?.recaps ?? [], (recap) => recap.recordings.at(-1)?.id ?? ""), [days]);
}

function withNewest(old: Days | null, newest: Days): Days {
  const last = newest.recaps.at(-1)?.day;
  // Without a day that both have, there may be some between them that were never loaded.
  if (!old || !last || !old.recaps.some(({ day }) => day === last)) return newest;
  const older = old.recaps.filter(({ day }) => day < last);
  return {
    recaps: [...newest.recaps, ...older],
    next_before: older.length ? old.next_before : newest.next_before,
  };
}

/** The last answer stays while the next one is on its way, so it can come here twice. */
function withOlder(old: Days, older: Days): Days {
  const last = old.recaps.at(-1)?.day ?? "";
  const first = older.recaps[0]?.day;
  if (!first || first >= last) return old;
  return { recaps: [...old.recaps, ...older.recaps], next_before: older.next_before };
}

/** Kept here, because the list is gone while a recording is open on a narrow page. */
const opened = new Set<string>();

/** What happened on a day, and what is left to do, folded because there can be many of those. */
export function DayRecap({ recap: { day, status, text, recordings, action_items } }: { recap: Recap }) {
  // The newest recording first, as in the list under it. Within a recording, in the order it was said.
  const items = recordings
    .toReversed()
    .flatMap((recording) =>
      action_items
        .filter(({ recording_id }) => recording_id === recording.id)
        .map((item) => ({ ...item, time: whenSaid(item) ?? nameOf(recording) })),
    );
  return (
    <div class="recap">
      {status === "failed" ? <NotWritten what="this day's recap" /> : text && <p>{text}</p>}
      {items.length > 0 && (
        <details
          open={opened.has(day)}
          onToggle={({ currentTarget }) => opened[currentTarget.open ? "add" : "delete"](day)}
        >
          <summary>
            {counted(items.length, "action item")}
            <Icon name="down" />
          </summary>
          <ul class="items">
            {items.map(({ recording_id, time, text, start_ms }) => (
              <li key={`${recording_id} ${start_ms} ${text}`}>
                <Link to={{ recording: recording_id, at: start_ms }} plays>
                  <span class="time">{time}</span>
                  <span>{text}</span>
                </Link>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
