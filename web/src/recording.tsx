import type { ComponentChildren } from "preact";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import { CorrectingProvider, type Fields, openFields, Unplaced, useCorrecting } from "./correcting.tsx";
import { Icon } from "./icon.tsx";
import { Message, ServerProblem, Waiting } from "./message.tsx";
import type { Place } from "./place.ts";
import { Player } from "./player.ts";
import { PlayerBar } from "./player-bar.tsx";
import { withoutMoving } from "./scroll.ts";
import {
  away,
  type Corrections,
  type Match,
  type Opened as OpenedAnswer,
  openSession,
  type Recording,
  type Summary,
  type Transcript,
  useAnswer,
  useEvery,
  useInTurn,
} from "./server.ts";
import { NamingProvider, useNaming } from "./speaker.tsx";
import { useStore } from "./store.ts";
import { Summarized } from "./summary.tsx";
import { day, fullNameOf, nameOf } from "./text.ts";
import { Lines } from "./transcript.tsx";
import { withLines } from "./words.ts";

interface Properties {
  id: string;
  /** What the list or a search result already says about it. */
  known: Recording | undefined;
  matches: Match[];
  here: Place;
  onAnswer: (recording: Recording) => void;
  /** After the owner corrected something in it. */
  onCorrected: () => void;
  /** The way back to the list, where the list is on a page of its own. */
  back: ComponentChildren;
  /** What the app has to say, where the list isn't there to say it. */
  notice: ComponentChildren;
}

export function RecordingPage({ id, known, matches, here, onAnswer, onCorrected, back, notice }: Properties) {
  const [answer, askAgain] = useAnswer<{ recording: Recording }>(`/v1/recordings/${encodeURIComponent(id)}`);
  const recording = answer.state === "ready" ? answer.value.recording : known;
  const isTyping = useStore(openFields) > 0;
  const last = useRef(recording);
  if (answer.state !== "refused") last.current = recording;
  const shown = answer.state !== "refused" ? recording : isTyping ? last.current : undefined;
  const isDone = recording && ["ready", "failed"].includes(recording.transcript_status);
  useEvery(isDone ? 30 : 5, askAgain);

  useEffect(() => {
    if (answer.state === "ready") onAnswer(answer.value.recording);
  }, [answer, onAnswer]);
  const onChange = useCallback(() => {
    askAgain();
    onCorrected();
  }, [askAgain, onCorrected]);

  if (shown)
    return (
      <Opened
        recording={shown}
        matches={matches}
        here={here}
        back={back}
        notice={notice}
        onChange={onChange}
      />
    );
  return (
    <>
      <div class="top">
        {back}
        {notice}
      </div>
      {answer.state !== "refused" ? (
        <Waiting>Loading recording</Waiting>
      ) : answer.error.status === 404 ? (
        <Message icon="alert" title="Recording not found">
          <p>Your server has no recording at this address.</p>
        </Message>
      ) : (
        <ServerProblem title="Can't show this recording" askAgain={askAgain} />
      )}
    </>
  );
}

type OpenedProperties = Pick<Properties, "matches" | "here" | "back" | "notice"> & {
  recording: Recording;
  /** After something here has changed what the list says about it. */
  onChange: () => void;
};

function Opened({ recording, matches, here, back, notice, onChange }: OpenedProperties) {
  const title = useRef<HTMLHeadingElement>(null);
  const { started_at, duration_ms } = recording;
  const name = fullNameOf(recording);
  useEffect(() => {
    document.title = name;
  }, [name]);
  useLayoutEffect(() => {
    const isBackAtLink = here.link !== null && document.getElementById(here.link) !== null;
    if (here.recording && here.by !== "address" && !isBackAtLink)
      title.current?.focus({ preventScroll: true });
  }, [here.visit]);

  const heading = (action?: ComponentChildren) => (
    <div class="heading">
      {back}
      <div class="title">
        <h1 ref={title} tabIndex={-1}>
          {nameOf(recording)}
        </h1>
        <p class="secondary">{started_at ? day(new Date(started_at)) : "Date unknown"}</p>
      </div>
      {action}
    </div>
  );
  if (duration_ms > 0)
    return (
      <Playable
        recording={recording}
        matches={matches}
        here={here}
        heading={heading}
        notice={notice}
        onChange={onChange}
      />
    );
  return (
    <>
      <div class="top">
        {heading()}
        {notice}
      </div>
      <Message icon="lock" title="Can't play this recording">
        <p>It was encrypted for the Limitless app, and only Limitless had the key.</p>
      </Message>
    </>
  );
}

/** For a title that the owner gave, on a server whose model has been turned off since. */
const NO_SUMMARY = { status: "ready", summary: null, action_items: [] } as const;

function Playable({
  recording,
  matches,
  here,
  heading,
  notice,
  onChange,
}: Omit<OpenedProperties, "back"> & {
  /** Which recording it is, with something that can be done at its end. */
  heading: (action?: ComponentChildren) => ComponentChildren;
}) {
  const { id, duration_ms, last_page, has_encrypted_audio, transcript_status, title } = recording;
  const [player] = useState(() => new Player(id, duration_ms));
  useEffect(() => () => player.close(), [player]);
  useEffect(() => player.grow(duration_ms), [player, duration_ms]);
  useLayoutEffect(() => {
    if (!here.recording || here.at === null) return;
    if (here.plays) player.playFrom(here.at);
    else player.seek(here.at);
  }, [player, here.visit]);

  // The words so far stay while the server hears the rest of a recording that has grown.
  const [transcript, setTranscript] = useState<Transcript | null>(null);
  // An open field goes with the line or title it is over. So if the server no longer has that, it stays on
  // the page until the field closes, and nobody loses what they typed.
  const [fields] = useState<Fields>(() => ({ open: new Set(), isFinishing: false, onClose: () => {} }));
  const newest = useRef<{ transcript?: Transcript; about?: OpenedAnswer }>({});
  const showTranscript = useCallback(
    (next: Transcript) => {
      newest.current.transcript = next;
      const lines = [...fields.open].flatMap(({ line }) => line ?? []);
      setTranscript((old) => {
        const now = old && lines.length > 0 ? withLines(old, next, lines) : next;
        // An answer that says the same doesn't redraw a day of talk.
        return JSON.stringify(old) === JSON.stringify(now) ? old : now;
      });
    },
    [fields],
  );
  const path = `/v1/recordings/${encodeURIComponent(id)}/transcript`;
  const [summary, setSummary] = useState<Summary | null>(null);
  const [calledIt, setCalledIt] = useState<string | null>(null);
  const [corrections, setCorrections] = useState<Corrections | null>(null);
  const [isWriting, setWriting] = useState(false);
  const [answer, askAgain, forgetOld] = useAnswer<OpenedAnswer>(
    transcript_status === "ready" ? path : null,
    // The summary is written after the transcript, and the recording gets its title then.
    `${last_page} ${title}`,
  );
  const showAbout = useCallback(
    (next: OpenedAnswer) => {
      newest.current.about = next;
      const { recording, summary, corrections } = next;
      const isWaiting = summary?.status === "queued" || summary?.status === "running";
      const stays =
        (isWaiting && !summary.summary) ||
        (recording.title === null && [...fields.open].some(({ line }) => line === null));
      setSummary((old) => (stays && old ? old : summary));
      setCalledIt((old) => recording.title ?? (isWaiting || stays ? old : null));
      setCorrections(corrections);
      setWriting(isWaiting && recording.title !== null);
    },
    [fields],
  );
  const show = useCallback(
    (next: OpenedAnswer) => {
      if (next.transcript.status !== "ready") return;
      withoutMoving(() => {
        showTranscript(next.transcript);
        showAbout(next);
      });
    },
    [showTranscript, showAbout],
  );
  fields.onClose = useCallback(() => {
    const { transcript, about } = newest.current;
    withoutMoving(() => {
      if (transcript) showTranscript(transcript);
      if (about) showAbout(about);
    });
  }, [showTranscript, showAbout]);
  // At once. After the next frame it could take a correction off the page that was answered in between.
  useLayoutEffect(() => {
    if (answer.state === "ready") show(answer.value);
  }, [answer, show]);

  const isLabeling = transcript?.speakers_status === "queued";
  const isRemaking = transcript?.again === "queued" || transcript?.again === "running";
  const isWaiting = isRemaking || isLabeling || isWriting;
  // Seldom, because it can take hours and each answer has every word in it. A summary that is written again
  // can come with the same title, so nothing else says that it is there.
  useEvery(
    30,
    useCallback(() => isWaiting && askAgain(), [isWaiting, askAgain]),
  );
  // Only a server with a language model writes summaries.
  const has = {
    hasSpeakers: Boolean(transcript?.speakers.length || transcript?.lines_named),
    canAsk: summary !== null,
  };
  const inTurn = useInTurn();
  const naming = useNaming(
    id,
    has,
    inTurn,
    useCallback(
      (transcript: Transcript) => {
        showTranscript(transcript);
        forgetOld();
      },
      [showTranscript, forgetOld],
    ),
  );

  const [isCorrecting, setCorrecting] = useState(false);
  const correcting = useCorrecting(
    id,
    isCorrecting,
    inTurn,
    fields,
    useCallback(
      (opened: OpenedAnswer) => {
        show(opened);
        forgetOld();
        onChange();
      },
      [show, forgetOld, onChange],
    ),
  );
  // A transcript that is being made again takes no corrections until it is done.
  const canCorrect = Boolean(transcript?.segments.length) && transcript_status === "ready";
  const turn = async () => {
    if (!isCorrecting || (await correcting.finish())) withoutMoving(() => setCorrecting(!isCorrecting));
  };

  return (
    <CorrectingProvider value={correcting}>
      <div class="top">
        {heading(
          (canCorrect || isCorrecting) && (
            <button type="button" class="link" onClick={turn}>
              {isCorrecting ? "Done" : "Correct words"}
            </button>
          ),
        )}
        <PlayerBar player={player} lengthMs={duration_ms} />
        {notice}
      </div>
      <Broken player={player} />
      {has_encrypted_audio && (
        <p class="state">
          <Icon name="lock" />
          Part of this recording is encrypted and left out.
        </p>
      )}
      {isRemaking && (
        <p class="state">
          <Icon name="clock" />
          Your server is making a new transcript. This one stays until it's ready.
        </p>
      )}
      {transcript?.again === "failed" && (
        <p class="state">
          <Icon name="alert" />
          Your server couldn't make a new transcript, so this one stays.
        </p>
      )}
      {(summary || calledIt) && (
        <Summarized
          title={calledIt}
          written={corrections?.written_title ?? null}
          summary={summary ?? NO_SUMMARY}
          language={transcript?.language ?? undefined}
          lengthMs={duration_ms}
          player={player}
        />
      )}
      {corrections && <Unplaced corrections={corrections.unplaced} lengthMs={duration_ms} player={player} />}
      {transcript && transcript.segments.length > 0 && (
        <NamingProvider value={naming}>
          <Lines
            transcript={transcript}
            matches={matches}
            lengthMs={duration_ms}
            player={player}
            at={here.recording ? here.at : null}
            visit={here.visit}
          />
        </NamingProvider>
      )}
      <WithoutWords recording={recording} transcript={transcript} />
      {!transcript &&
        transcript_status === "ready" &&
        (answer.state === "refused" ? (
          <ServerProblem title="Can't show the transcript" askAgain={askAgain} />
        ) : (
          <Waiting>Loading transcript</Waiting>
        ))}
    </CorrectingProvider>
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
            Your server couldn't make a transcript of{" "}
            {hasSome ? "the rest of this recording" : "this recording"}. You can still play it.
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
