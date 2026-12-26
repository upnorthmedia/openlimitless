import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import { Icon } from "./icon.tsx";
import { Message, ServerProblem, Waiting } from "./message.tsx";
import type { Place } from "./place.ts";
import { Player } from "./player.ts";
import { PlayerBar } from "./player-bar.tsx";
import {
  away,
  type Match,
  openSession,
  type Recording,
  type Transcript,
  useAnswer,
  useEvery,
} from "./server.ts";
import { useStore } from "./store.ts";
import { day, fullNameOf, nameOf } from "./text.ts";
import { Lines } from "./transcript.tsx";

interface Properties {
  id: string;
  /** What the list or a search result already says about it. */
  known: Recording | undefined;
  matches: Match[];
  here: Place;
  onAnswer: (recording: Recording) => void;
}

export function RecordingPage({ id, known, matches, here, onAnswer }: Properties) {
  const [answer, askAgain] = useAnswer<{ recording: Recording }>(`/v1/recordings/${encodeURIComponent(id)}`);
  const recording = answer.state === "ready" ? answer.value.recording : known;
  const isDone = recording && ["ready", "failed"].includes(recording.transcript_status);
  useEvery(isDone ? 30 : 5, askAgain);

  useEffect(() => {
    if (answer.state === "ready") onAnswer(answer.value.recording);
  }, [answer, onAnswer]);

  if (answer.state === "refused") {
    if (answer.error.status !== 404)
      return <ServerProblem title="Can't show this recording" askAgain={askAgain} />;
    return (
      <Message icon="alert" title="Recording not found">
        <p>Your server has no recording at this address.</p>
      </Message>
    );
  }
  if (!recording) return <Waiting>Loading recording</Waiting>;
  return <Opened recording={recording} matches={matches} here={here} />;
}

function Opened({ recording, matches, here }: { recording: Recording; matches: Match[]; here: Place }) {
  const title = useRef<HTMLHeadingElement>(null);
  const { started_at, has_encrypted_audio, duration_ms } = recording;
  const name = fullNameOf(recording);
  useEffect(() => {
    document.title = name;
  }, [name]);
  useLayoutEffect(() => {
    if (here.recording && here.by !== "address") title.current?.focus({ preventScroll: true });
  }, [here.visit]);

  return (
    <>
      <div class="title">
        <h1 ref={title} tabIndex={-1}>
          {nameOf(recording)}
        </h1>
        <p class="secondary">{started_at ? day(new Date(started_at)) : "Date unknown"}</p>
        {has_encrypted_audio && duration_ms > 0 && (
          <p class="state">
            <Icon name="lock" />
            Part of this recording is encrypted and left out.
          </p>
        )}
      </div>
      {duration_ms > 0 ? (
        <Playable recording={recording} matches={matches} here={here} />
      ) : (
        <Message icon="lock" title="Can't play this recording">
          <p>It was encrypted for the Limitless app, and only Limitless had the key.</p>
        </Message>
      )}
    </>
  );
}

function Playable({ recording, matches, here }: { recording: Recording; matches: Match[]; here: Place }) {
  const { id, duration_ms, last_page, transcript_status } = recording;
  const [player] = useState(() => new Player(id, duration_ms));
  useEffect(() => () => player.close(), [player]);
  useEffect(() => player.grow(duration_ms), [player, duration_ms]);
  useLayoutEffect(() => {
    if (here.recording && here.at !== null) player.seek(here.at);
  }, [player, here.visit]);

  // The words so far stay while the server hears the rest of a recording that has grown.
  const [transcript, setTranscript] = useState<Transcript | null>(null);
  const path = `/v1/recordings/${encodeURIComponent(id)}/transcript`;
  const [answer, askAgain] = useAnswer<{ transcript: Transcript }>(
    transcript_status === "ready" ? path : null,
    last_page,
  );
  useEffect(() => {
    if (answer.state === "ready" && answer.value.transcript.status === "ready")
      setTranscript(answer.value.transcript);
  }, [answer]);

  return (
    <>
      <PlayerBar player={player} lengthMs={duration_ms} />
      <Broken player={player} />
      {transcript && transcript.segments.length > 0 && (
        <Lines
          transcript={transcript}
          matches={matches}
          lengthMs={duration_ms}
          player={player}
          at={here.recording ? here.at : null}
          visit={here.visit}
        />
      )}
      <WithoutWords recording={recording} transcript={transcript} />
      {!transcript && transcript_status === "ready" && answer.state === "refused" && (
        <ServerProblem title="Can't show the transcript" askAgain={askAgain} />
      )}
    </>
  );
}

/** Why some or all of the words are missing. */
function WithoutWords({ recording, transcript }: { recording: Recording; transcript: Transcript | null }) {
  const hasSome = Boolean(transcript?.segments.length);
  switch (recording.transcript_status) {
    case "ready":
      if (!transcript || hasSome) return null;
      return (
        <Message icon="audio" title="No words found">
          <p>Your server didn't hear anyone speak. You can still play the recording.</p>
        </Message>
      );
    case "failed":
      return (
        <Message icon="alert" title="Could not transcribe">
          <p>
            Your server couldn't turn {hasSome ? "the rest of this recording" : "this recording"} into text.
            You can still play it.
          </p>
        </Message>
      );
    default:
      return (
        <Message icon="clock" title="Transcript not ready">
          <p>
            {hasSome ? "The rest" : "It"} appears here when your server finishes it. You can play the
            recording now.
          </p>
        </Message>
      );
  }
}

function Broken({ player }: { player: Player }) {
  const isBroken = useStore(player.now, (now) => now.isBroken);
  const isAway = useStore(away);
  // The audio element doesn't say why. If the server is away or the session ended, asking finds out.
  useEffect(() => {
    if (isBroken) openSession();
  }, [isBroken]);
  const wasAway = useRef(false);
  useEffect(() => {
    if (wasAway.current && !isAway && player.now.value.isBroken) player.loadAgain();
    wasAway.current = isAway;
  }, [isAway, player]);
  if (!isBroken || isAway) return null;
  return (
    <div role="alert">
      <Message icon="alert" title="Can't play this recording">
        <p>Your server didn't send its audio.</p>
        <button type="button" class="button" onClick={() => player.play()}>
          Try again
        </button>
      </Message>
    </div>
  );
}
