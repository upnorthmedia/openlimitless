import { useCallback, useEffect, useLayoutEffect, useMemo, useRef } from "preact/hooks";
import type { Player } from "./player.ts";
import { onScroll, show } from "./scroll.ts";
import type { Match, Segment, Transcript } from "./server.ts";
import { useStore } from "./store.ts";
import { clock } from "./text.ts";
import { isPartOf, pieces, spokenAt } from "./words.ts";

interface LineProperties {
  segment: Segment;
  lengthMs: number;
  language: string | undefined;
  matches: Match[];
  /** Which of its words is being spoken. */
  spoken: number | null;
}

function Line({ segment, lengthMs, language, matches, spoken }: LineProperties) {
  const at = clock(segment.start_ms, lengthMs);
  const here = matches.filter((match) => isPartOf(match, segment.start_ms, segment.end_ms));
  const isFound = (start: number, end: number) => here.some((match) => isPartOf(match, start, end));
  const isWhole = !segment.words.length && isFound(segment.start_ms, segment.end_ms);
  return (
    <li>
      <button type="button" data-from={segment.start_ms} aria-label={`Play from ${at}`}>
        {at}
      </button>
      <p lang={language}>
        {isWhole ? (
          <mark>{segment.text}</mark>
        ) : (
          pieces(segment).map(({ text, word: index }) => {
            const word = index === null ? undefined : segment.words[index];
            if (!word) return text;
            const Tag = isFound(word.s, word.e) ? "mark" : "span";
            return (
              <Tag class={index === spoken ? "word spoken" : "word"} data-from={word.s}>
                {text}
              </Tag>
            );
          })
        )}
      </p>
    </li>
  );
}

export function Lines({
  transcript: { segments, language },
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
  const isPlaying = useStore(player.now, (now) => now.isPlaying);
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
  const drawn = useMemo(
    () =>
      segments.map((segment) => (
        <Line
          key={segment.start_ms}
          segment={segment}
          lengthMs={lengthMs}
          language={language ?? undefined}
          matches={matches}
          spoken={null}
        />
      )),
    [segments, lengthMs, language, matches],
  );

  useEffect(() => onScroll(() => (isFollowing.current = false)), []);
  useEffect(() => {
    if (isPlaying) isFollowing.current = true;
  }, [isPlaying]);
  // `visit` is here because somebody can open the same moment again.
  useLayoutEffect(() => {
    const opened = at === null ? null : spokenAt(segments, at);
    const element = opened && list.current?.children[opened.line];
    if (element) show(element, "instant");
  }, [segments, at, visit]);
  useEffect(() => {
    if (line === null || !isFollowing.current) return;
    const element = list.current?.children[line];
    if (element) show(element.querySelector(".spoken") ?? element, "smooth");
  }, [line, word]);

  function press(event: MouseEvent): void {
    const pressed = event.target instanceof Element ? event.target.closest<HTMLElement>("[data-from]") : null;
    // Letting go after selecting words to copy is also a click on one.
    if (!pressed || (pressed.matches(".word") && !getSelection()?.isCollapsed)) return;
    isFollowing.current = true;
    player.playFrom(Number(pressed.dataset.from));
  }

  return (
    // biome-ignore lint/a11y/useKeyWithClickEvents: with a keyboard, the time beside each line does this.
    <ol class="transcript" ref={list} onClick={press}>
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
