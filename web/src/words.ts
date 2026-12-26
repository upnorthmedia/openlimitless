/** Which words are where, in a transcript's text and in its audio. */

import type { Match, Segment } from "./server.ts";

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

/** What is being said at a time. A pause belongs to the line before it. */
export function spokenAt(segments: Segment[], milliseconds: number): Spoken | null {
  const line = reached(segments.length, (index) => segments[index]?.start_ms ?? 0, milliseconds) - 1;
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
