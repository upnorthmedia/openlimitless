import { useCallback, useEffect, useLayoutEffect, useMemo, useRef } from "preact/hooks";
import { CorrectableLine, useIsCorrecting } from "./correcting.tsx";
import type { Player } from "./player.ts";
import { onScroll, show } from "./scroll.ts";
import type { Match, Speaker, Transcript } from "./server.ts";
import { SpeakerName } from "./speaker.tsx";
import { useStore } from "./store.ts";
import { momentOf } from "./text.ts";
import { isPartOf, matchesOf, type Place, pieces, placesOf, spokenAt } from "./words.ts";

/** For a list whose times and words each say in `data-from` where they are. */
export function playPressed(event: MouseEvent, player: Player): void {
  const pressed = event.target instanceof Element ? event.target.closest<HTMLElement>("[data-from]") : null;
  // Letting go after selecting words to copy is also a click on one.
  if (!pressed || (pressed.matches(".word") && !getSelection()?.isCollapsed)) return;
  player.playFrom(Number(pressed.dataset.from));
}

interface LineProperties {
  place: Place;
  /** Who begins to speak with this line. Null when nobody can tell, and undefined when it goes on. */
  speaker: Speaker | null | undefined;
  /** The lines around it until somebody else speaks. */
  turn: Place[];
  lengthMs: number;
  language: string | undefined;
  /** Those that are in this line. */
  matches: Match[];
  /** Which of its words is being spoken. */
  spoken: number | null;
}

function Line({ place, speaker, turn, lengthMs, language, matches, spoken }: LineProperties) {
  const isCorrecting = useIsCorrecting();
  const { segment } = place;
  const at = momentOf(segment, lengthMs);
  // A search by meaning finds a whole line and not a word of it.
  const isWhole = matches.some(
    ({ start_ms, end_ms }) => start_ms === segment.start_ms && end_ms === segment.end_ms,
  );
  const words = pieces(segment).map(({ text, word: index }) => {
    const word = index === null ? undefined : segment.words[index];
    if (!word) return text;
    const Tag = !isWhole && matches.some((match) => isPartOf(match, word.s, word.e)) ? "mark" : "span";
    return (
      <Tag
        class={index === spoken ? "word spoken" : "word"}
        data-from={isCorrecting ? undefined : word.s}
        data-word={isCorrecting ? index : undefined}
      >
        {text}
      </Tag>
    );
  });
  const said = isWhole ? <mark>{words}</mark> : words;
  return (
    <li>
      {speaker !== undefined && <SpeakerName speaker={speaker} turn={turn} lengthMs={lengthMs} />}
      <button type="button" data-from={segment.start_ms} aria-label={`Play from ${at}`}>
        {at}
      </button>
      <div class="said" lang={language}>
        {isCorrecting ? <CorrectableLine place={place} words={said} /> : <p>{said}</p>}
      </div>
    </li>
  );
}

export function Lines({
  transcript: { segments, speakers, lines_named, language },
  matches,
  lengthMs,
  player,
  at,
  visit,
}: {
  transcript: Transcript;
  matches: Match[];
  lengthMs: number;
  player: Player;
  /** The moment to open at, and which opening this is. */
  at: number | null;
  visit: number;
}) {
  const list = useRef<HTMLOListElement>(null);
  const isFollowing = useRef(true);
  const lastOpened = useRef<number | null>(null);
  const asked = useStore(player.now, (now) => now.asked);
  const place = useCallback(
    ({ isPlaced, milliseconds }: Player["now"]["value"]) =>
      isPlaced ? spokenAt(segments, milliseconds) : null,
    [segments],
  );
  const line = useStore(
    player.now,
    useCallback((now) => place(now)?.line ?? null, [place]),
  );
  const word = useStore(
    player.now,
    useCallback((now) => place(now)?.word ?? null, [place]),
  );

  // Preact skips an element it has drawn before, so a new word redraws one line and not a day of talk.
  const drawn = useMemo(() => {
    const byNumber = new Map(speakers.map((speaker) => [speaker.number, speaker]));
    // By number and not by name: each of two speakers with one name can still be told who they are.
    const beginning = (index: number) => {
      const number = segments[index]?.speaker ?? null;
      const goesOn = index > 0 && number === segments[index - 1]?.speaker;
      if ((speakers.length === 0 && !lines_named) || goesOn) return undefined;
      return number === null ? null : byNumber.get(number);
    };
    const places = placesOf(segments);
    const found = matchesOf(segments, matches);
    let turn: Place[] = [];
    const turns = places.map((place, index) => {
      if (beginning(index) !== undefined) turn = [];
      turn.push(place);
      return turn;
    });
    return places.map((place, index) => (
      <Line
        key={place.key}
        place={place}
        speaker={beginning(index)}
        turn={turns[index] ?? []}
        lengthMs={lengthMs}
        language={language ?? undefined}
        matches={found[index] ?? []}
        spoken={null}
      />
    ));
  }, [segments, speakers, lines_named, lengthMs, language, matches]);

  useEffect(() => onScroll(() => (isFollowing.current = false)), []);
  useLayoutEffect(() => {
    let lastAsked = player.now.value.asked;
    return player.now.watch(() => {
      const next = player.now.value.asked;
      // Follow when Play is pressed, before a later focus or scroll asks the page to stay put.
      if (next !== lastAsked) isFollowing.current = true;
      lastAsked = next;
    });
  }, [player]);
  // Once for each time it is opened: the words of a recording that has grown don't take the page back there.
  useLayoutEffect(() => {
    if (at === null || lastOpened.current === visit) return;
    const element = list.current?.children[spokenAt(segments, at)?.line ?? 0];
    if (!element) return;
    show(element, "instant");
    lastOpened.current = visit;
  }, [segments, at, visit]);
  useEffect(() => {
    if (line === null || !isFollowing.current) return;
    const element = list.current?.children[line];
    if (element) show(element.querySelector(".spoken") ?? element, "smooth");
  }, [line, word, asked]);

  return (
    // biome-ignore lint/a11y/useKeyWithClickEvents: with a keyboard, the time beside each line does this.
    <ol
      class="transcript"
      ref={list}
      onClick={(event) => playPressed(event, player)}
      onFocusIn={({ target }) => {
        // The words being played would take away the form that somebody is writing in.
        if (target instanceof Element && target.closest(".speaker, .correction")) isFollowing.current = false;
      }}
    >
      {drawn.map((element, index) =>
        index === line && word !== null ? (
          <Line {...element.props} key={element.key} spoken={word} />
        ) : (
          element
        ),
      )}
    </ol>
  );
}
