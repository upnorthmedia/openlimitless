/** Which words are where, in a transcript's text and in its audio. */

import type { Match, Segment, Transcript } from "./server.ts";

/** A word, or what stands between words. Joined, the pieces are the segment's text as it was written. */
export interface Piece {
  text: string;
  word: number | null;
}

/** Looks words up in the text to keep its own spacing, which languages such as Japanese don't have. */
export function pieces(segment: Segment): Piece[] {
  const found: Piece[] = [];
  let from = 0;
  segment.words.forEach((word, index) => {
    const spelled = word.w.trim();
    const at = spelled ? segment.text.indexOf(spelled, from) : -1;
    if (at < 0) return;
    if (at > from) found.push({ text: segment.text.slice(from, at), word: null });
    found.push({ text: spelled, word: index });
    from = at + spelled.length;
  });
  if (from < segment.text.length) found.push({ text: segment.text.slice(from), word: null });
  return found;
}

/** A line of the transcript on the page. */
export interface Place {
  /** Tells it from the others: when it begins, which it is of those that begin then, and of how many. */
  key: string;
  /** Which it is of the lines that begin then, from 1. */
  number: number;
  /** How many lines begin then. */
  count: number;
  segment: Segment;
}

export function placesOf(segments: Segment[]): Place[] {
  const all = new Map<number, number>();
  for (const { start_ms } of segments) all.set(start_ms, (all.get(start_ms) ?? 0) + 1);
  const passed = new Map<number, number>();
  return segments.map((segment) => {
    const { start_ms } = segment;
    const number = (passed.get(start_ms) ?? 0) + 1;
    const count = all.get(start_ms) ?? 1;
    passed.set(start_ms, number);
    return { key: `${start_ms} ${number}/${count}`, number, count, segment };
  });
}

/**
 * The newer transcript, unless one of these lines is not in it. Then it is the older one, with what its lines
 * say now. Of several lines that begin at once, only the one that says the same is known to be it.
 */
export function withLines(older: Transcript, newer: Transcript, lines: Place[]): Transcript {
  const now = new Map(placesOf(newer.segments).map(({ key, segment }) => [key, segment]));
  const find = ({ key, count, segment }: Place) => {
    const same = now.get(key);
    return same && (count === 1 || same.text === segment.text) ? same : null;
  };
  if (lines.every(find)) return newer;
  const segments = placesOf(older.segments).map((place) => {
    const same = find(place);
    return same ? { ...same, speaker: place.segment.speaker } : place.segment;
  });
  return { ...older, segments };
}

/** How many of these rising times have come by now. */
function reached(count: number, timeOf: (index: number) => number, milliseconds: number): number {
  let low = 0;
  let high = count;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (timeOf(middle) <= milliseconds) low = middle + 1;
    else high = middle;
  }
  return low;
}

export interface Spoken {
  line: number;
  /** Null in a pause. */
  word: number | null;
}

/**
 * What is being said at a time. Of people who talk at once it is who began last, for as long as that one goes on.
 * A pause belongs to the line that ended before it.
 */
export function spokenAt(segments: Segment[], milliseconds: number): Spoken | null {
  const endOf = (index: number) => segments[index]?.end_ms ?? 0;
  // A line without length still is at a moment.
  const goesOn = (index: number) =>
    milliseconds < Math.max(endOf(index), (segments[index]?.start_ms ?? 0) + 1);
  let line = reached(segments.length, (index) => segments[index]?.start_ms ?? 0, milliseconds) - 1;
  // Asked many times a second, so the lines before it are looked at only after an interruption and in a pause.
  for (let before = line - 1; before >= 0 && !goesOn(line); before--)
    if (goesOn(before) || endOf(before) > endOf(line)) line = before;
  const words = segments[line]?.words;
  if (!words) return null;
  const index = reached(words.length, (index) => words[index]?.s ?? 0, milliseconds) - 1;
  const word = words[index];
  // Engines sometimes give a short word no length. It still has to be markable.
  return { line, word: word && milliseconds < Math.max(word.e, word.s + 1) ? index : null };
}

export function isPartOf(match: Match, start: number, end: number): boolean {
  // Something without length overlaps nothing, and the next word can start at the same time.
  return (start === match.start_ms && end === match.end_ms) || (start < match.end_ms && match.start_ms < end);
}

/**
 * For each line, the matches that are in it. A match says when something was said, so of lines at the same time it is
 * in those that say it. Where the words are others by now, the time is all there is.
 */
export function matchesOf(segments: Segment[], matches: Match[]): Match[][] {
  const found: Match[][] = segments.map(() => []);
  for (const match of matches) {
    // A word without length can be at either end.
    const then = [...segments.entries()].filter(
      ([, { start_ms, end_ms }]) => start_ms <= match.end_ms && match.start_ms <= end_ms,
    );
    const saying = [isSaidIn, isQuotedFrom]
      .map((says) => then.filter(([, segment]) => says(match, segment)))
      .find((lines) => lines.length > 0);
    for (const [line] of saying ?? then) found[line]?.push(match);
  }
  return found;
}

/** Whether the match is one of the words, or all of the line. */
function isSaidIn(match: Match, { text, words }: Segment): boolean {
  return match.text === text.trim() || words.some(({ w, s, e }) => w === match.text && isPartOf(match, s, e));
}

/** What an answer quotes is all of the lines that its words are in, with a space between them. */
function isQuotedFrom(match: Match, { text }: Segment): boolean {
  return ` ${match.text} `.includes(` ${text.trim()} `);
}

const isSign = (character = "") => /[\p{P}\p{S}]/u.test(character);

/** The part of what was heard that the text has other words for. */
export function misheard(heard: string, text: string): string {
  const was = heard.split(/\s+/);
  const now = text.split(/\s+/);
  const shorter = Math.min(was.length, now.length);
  let start = 0;
  while (start < shorter && was[start] === now[start]) start++;
  let end = was.length;
  const more = now.length - was.length;
  while (end > start && end + more > start && was[end - 1] === now[end + more - 1]) end--;
  // A word that was only missing leaves nothing, so the words beside it say where.
  if (start === end) return was.slice(Math.max(start - 1, 0), end + 1).join(" ");
  const wrong = was.slice(start, end);
  const right = now.slice(start, end + more);
  // A name that is said twice is misheard twice, and naming it once is enough.
  const words = new Set(wrong.flatMap((word, at) => (word === right[at] ? [] : bare(word, right[at]))));
  const [word] = words;
  return more === 0 && words.size === 1 && word ? word : bare(wrong.join(" "), right.join(" "));
}

/** Without the signs around it, unless those are what changed. */
function bare(wrong: string, right = ""): string {
  let [part, instead] = [wrong, right];
  while (part.length > 1 && isSign(part[0]) && part[0] === instead[0])
    [part, instead] = [part.slice(1), instead.slice(1)];
  while (part.length > 1 && isSign(part.at(-1)) && part.at(-1) === instead.at(-1))
    [part, instead] = [part.slice(0, -1), instead.slice(0, -1)];
  return part;
}

/** The text around a match, cut where the words that were found begin and end. */
export function snippetPieces(snippet: string, matches: Match[]): { text: string; found: boolean }[] {
  const words = matches.map((match) => match.text.replace(/^[\p{P}\s]+|[\p{P}\s]+$/gu, "")).filter(Boolean);
  if (!words.length) return [{ text: snippet, found: false }];
  // The first that fits is taken, and "meet" would hide the "meeting" that starts with it.
  words.sort((one, other) => other.length - one.length);
  // The browser knows where words end in languages that put no spaces between them.
  const parts = [...new Intl.Segmenter(undefined, { granularity: "word" }).segment(snippet)];
  const ends = new Set([...parts.map((part) => part.index), snippet.length]);
  const spelled = words.map((word) => word.replace(/[\\^$.*+?()[\]{}|]/g, "\\$&")).join("|");
  const found: { text: string; found: boolean }[] = [];
  let from = 0;
  for (const { 0: text, 1: word = "", index } of snippet.matchAll(new RegExp(`(${spelled})\\p{P}*`, "giu"))) {
    if (!ends.has(index) || !ends.has(index + word.length)) continue;
    if (index > from) found.push({ text: snippet.slice(from, index), found: false });
    found.push({ text, found: true });
    from = index + text.length;
  }
  if (from < snippet.length) found.push({ text: snippet.slice(from), found: false });
  return found;
}
