import { useCallback, useEffect, useMemo, useState } from "preact/hooks";
import { Icon } from "./icon.tsx";
import { Link } from "./link.tsx";
import { Message, ServerProblem, Waiting } from "./message.tsx";
import { type Page, withNewest } from "./page.ts";
import { DayRecap, type Recaps } from "./recaps.tsx";
import { ask, type Recording, Refused, session, useAnswer, useEvery } from "./server.ts";
import { Store, useStore } from "./store.ts";
import { day, length, nameOf } from "./text.ts";

const SHOWN = "recordings-without-words";

const wordlessShown = new Store(localStorage.getItem(SHOWN) !== null);
addEventListener("storage", () => wordlessShown.set(localStorage.getItem(SHOWN) !== null));

function showWordless(isShown: boolean): void {
  if (isShown) localStorage.setItem(SHOWN, "shown");
  else localStorage.removeItem(SHOWN);
  wordlessShown.set(isShown);
}

// docs/privacy.md: what a browser keeps, it keeps until somebody signs out.
session.watch(() => {
  if (session.value.state === "out") showWordless(false);
});

/** Those the list shows. One without words stays out of it, unless somebody asks for them. */
export function useListed(recordings: Recording[] | null): Recording[] {
  const isShown = useStore(wordlessShown);
  return useMemo(
    () => (recordings ?? []).filter(({ has_words }) => isShown || has_words !== false),
    [recordings, isShown],
  );
}

export interface Timeline {
  /** Newest first. Null until the server has answered. */
  recordings: Recording[] | null;
  problem: boolean;
  askAgain: () => void;
  /** Takes over what is newer about one of them, so that its row and its page never disagree. */
  update: (recording: Recording) => void;
  older: { get: () => void; isAsking: boolean; problem: boolean } | null;
}

export function useTimeline(): Timeline {
  const [page, setPage] = useState<Page | null>(null);
  const [newest, askAgain] = useAnswer<Page>("/v1/recordings");
  const [isAsking, setAsking] = useState(false);
  const [problem, setProblem] = useState(false);
  useEvery(30, askAgain);
  useEffect(() => {
    if (newest.state === "ready") setPage((old) => withNewest(old, newest.value));
  }, [newest]);

  const before = page?.next_before ?? null;
  const get = useCallback(async () => {
    if (before === null) return;
    setAsking(true);
    setProblem(false);
    try {
      const older = await ask<Page>(`/v1/recordings?before=${encodeURIComponent(before)}`);
      setPage((old) =>
        old?.next_before === before
          ? { ...older, recordings: [...old.recordings, ...older.recordings] }
          : old,
      );
    } catch (error) {
      setProblem(error instanceof Refused);
    }
    setAsking(false);
  }, [before]);

  const update = useCallback((newer: Recording) => {
    setPage(
      (old) =>
        old && { ...old, recordings: old.recordings.map((one) => (one.id === newer.id ? newer : one)) },
    );
  }, []);

  return {
    recordings: page?.recordings ?? null,
    problem: newest.state === "refused",
    askAgain,
    update,
    older: before === null ? null : { get, isAsking, problem },
  };
}

function State({ recording }: { recording: Recording }) {
  if (!recording.duration_ms || recording.transcript_status === "ready") return null;
  const failed = recording.transcript_status === "failed";
  return (
    <span class="mark secondary">
      <Icon name={failed ? "alert" : "clock"} />
      {failed ? "Could not transcribe" : "Transcript not ready"}
    </span>
  );
}

function Row({ recording, isCurrent }: { recording: Recording; isCurrent: boolean }) {
  return (
    <Link class="row" to={{ recording: recording.id }} isCurrent={isCurrent}>
      <span class="body">
        <span class="when">
          {nameOf(recording)}
          <State recording={recording} />
        </span>
        <span class="length time">
          {recording.duration_ms ? (
            length(recording.duration_ms)
          ) : (
            <>
              <Icon name="lock" />
              Encrypted
            </>
          )}
        </span>
        {recording.title && <span class="about">{recording.title}</span>}
      </span>
      <Icon name="right" />
    </Link>
  );
}

export function Recordings({
  timeline,
  recaps,
  current,
}: {
  timeline: Timeline;
  recaps: Recaps;
  current: string | null;
}) {
  const { recordings, older } = timeline;
  const listed = useListed(recordings);
  const isShown = useStore(wordlessShown);
  if (!recordings) {
    if (timeline.problem)
      return <ServerProblem title="Can't show your recordings" askAgain={timeline.askAgain} />;
    return <Waiting>Loading recordings</Waiting>;
  }
  const days = Map.groupBy(listed, ({ started_at }) =>
    started_at ? day(new Date(started_at)) : "Date unknown",
  );
  return (
    <>
      {recordings.some(({ has_words }) => has_words === false) && (
        <label class="check">
          <input type="checkbox" checked={isShown} onChange={() => showWordless(!isShown)} />
          Show recordings without words
        </label>
      )}
      {!listed.length && (
        <Message icon="audio" title="No words found">
          <p>Your server didn't hear anyone speak in these recordings.</p>
        </Message>
      )}
      {[...days].map(([name, recordings]) => (
        <section key={name}>
          <h2 class="day">{name}</h2>
          {recordings.flatMap(({ id }) =>
            (recaps.get(id) ?? []).map((recap) => <DayRecap key={recap.day} recap={recap} />),
          )}
          <ul class="rows">
            {recordings.map((recording) => (
              <li key={recording.id}>
                <Row recording={recording} isCurrent={recording.id === current} />
              </li>
            ))}
          </ul>
        </section>
      ))}
      {older?.problem && <ServerProblem title="Can't show older recordings" askAgain={older.get} />}
      {older && !older.problem && (
        <button type="button" class="button" onClick={older.get} aria-disabled={older.isAsking}>
          {older.isAsking ? "Loading recordings" : "Show older recordings"}
        </button>
      )}
    </>
  );
}
