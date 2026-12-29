import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import type { Segment, Transcript } from "./server.ts";
import { isPartOf, misheard, pieces, placesOf, snippetPieces, spokenAt, withLines } from "./words.ts";

// What a large model heard in the simulated pendant's speech.
const example = new URL("../../docs/api/examples/transcript.json", import.meta.url);
const segments: Segment[] = JSON.parse(readFileSync(example, "utf8")).transcript.segments;

function segment(text: string, ...words: string[]): Segment {
  return {
    text,
    speaker: null,
    heard: null,
    start_ms: 0,
    end_ms: words.length * 100,
    words: words.map((w, index) => ({ w, s: index * 100, e: index * 100 + 100 })),
  };
}

function spoken(milliseconds: number): string | null | undefined {
  const now = spokenAt(segments, milliseconds);
  return now && (now.word === null ? null : segments[now.line]?.words[now.word]?.w);
}

// The web app's brief: "tap a word to hear it, the spoken word highlighted".
test("the spoken word starts and ends when the server says, and a pause has none", () => {
  assert.equal(spoken(8679), "the");
  assert.equal(spoken(8680), "dentist,");
  assert.equal(spoken(8979), "dentist,");
  assert.equal(spoken(8980), null);
  assert.equal(spoken(9460), "and");
  assert.equal(spoken(11_700), null);
  assert.equal(spokenAt(segments, 11_700)?.line, 2);
  assert.equal(spokenAt([], 5), null);
  assert.equal(spokenAt([{ ...segment("late", "late"), start_ms: 50 }], 5), null);
});

test("a word that an engine gave no length can still be marked", () => {
  const short = { ...segment("a b", "a", "b"), words: [{ w: "a", s: 0, e: 0 }, { w: "b", s: 1, e: 9 }] }; // biome-ignore format: one line shows the times
  assert.deepEqual(spokenAt([short], 0), { line: 0, word: 0 });
  assert.deepEqual(spokenAt([short], 1), { line: 0, word: 1 });
});

test("the words of a line are its text, with its own spacing", () => {
  const lines = [
    ...segments,
    segment("今日は寒い。", "今日", "は", "寒い。"),
    segment("- Yes. - No, no.", "Yes.", "No,", "no."),
    segment("ten percent", "10%"),
    segment("quiet"),
  ];
  for (const line of lines) {
    const found = pieces(line);
    assert.equal(found.map(({ text }) => text).join(""), line.text);
  }
  const dashed = pieces(segment("- Yes. - No, no.", "Yes.", "No,", "no."));
  assert.deepEqual(
    dashed.map(({ text, word }) => [text, word]),
    [["- ", null], ["Yes.", 0], [" - ", null], ["No,", 1], [" ", null], ["no.", 2]], // biome-ignore format: pairs
  );
});

test("a match marks its own word and not the one that starts as it ends", () => {
  const dentist = { start_ms: 8680, end_ms: 8980, text: "dentist," };
  assert.equal(isPartOf(dentist, 8480, 8680), false);
  assert.equal(isPartOf(dentist, 8680, 8980), true);
  assert.equal(isPartOf(dentist, 8980, 9100), false);
  assert.equal(isPartOf({ start_ms: 5, end_ms: 5, text: "a" }, 5, 5), true);
});

// DESIGN.md, Search: a result has "the words around the match", and the match is marked.
test("a snippet marks whole words that were found, and nothing inside another word", () => {
  const found = (snippet: string, ...words: string[]) =>
    snippetPieces(
      snippet,
      words.map((text) => ({ start_ms: 0, end_ms: 1, text })),
    )
      .filter((piece) => piece.found)
      .map((piece) => piece.text);
  assert.deepEqual(found("… call the dentist, and send …", "dentist,"), ["dentist,"]);
  assert.deepEqual(found("The art of a Start. Art!", "art"), ["art", "Art!"]);
  assert.deepEqual(found("It cost $5 (more or less)", "(more"), ["more"]);
  assert.deepEqual(found("Meet before the meeting.", "meet", "meeting"), ["Meet", "meeting."]);
  assert.deepEqual(found("今日は寒い。", "寒い。"), ["寒い。"]);
  assert.deepEqual(found("nothing here", "-"), []);
  const snippet = "The art of a Start. Art!";
  const whole = snippetPieces(snippet, [{ start_ms: 0, end_ms: 1, text: "art" }]);
  assert.equal(whole.map(({ text }) => text).join(""), snippet);
});

// "Keep the heard words and the corrected words side by side". A line can have 30 words, so the page names only
// those that were wrong, and those beside a word that was missing. The iPhone app reads the same cases.
test("what was misheard is the words that were changed, and not the whole line", () => {
  const file = new URL("../../contracts/misheard-cases.json", import.meta.url);
  const cases: { text: string; heard: [string, string][] }[] = JSON.parse(readFileSync(file, "utf8"));
  assert.ok(cases.length > 0);
  for (const { text, heard } of cases)
    for (const [line, wrong] of heard) assert.equal(misheard(line, text), wrong, line);
});

// DESIGN.md, Corrections: "When a correction can't be saved, the reason is where it was typed, and what was typed
// is still there." A field goes with its line, and a transcript that is made again can put every line elsewhere.
test("a line that somebody corrects stays until the field closes, beside what the others say now", () => {
  const transcript = (...lines: [start_ms: number, text: string][]): Transcript => ({
    status: "ready",
    again: null,
    language: "en",
    speakers_status: "none",
    speakers: [],
    lines_named: false,
    segments: lines.map(([start_ms, text]) => ({ ...segment(text, ...text.split(" ")), start_ms })),
  });
  const said = ({ segments }: Transcript) => segments.map(({ start_ms, text }) => [start_ms, text]);
  const older = transcript([1000, "Call Onna"], [1000, "Onna knows"], [3000, "Bye"]);
  const places = placesOf(older.segments);
  const [first, last] = [places.slice(0, 1), places.slice(2)];

  const kept = transcript([1000, "Call Onna"], [1000, "Anna knows"], [3000, "Bye"]);
  assert.equal(withLines(older, kept, first), kept);
  const moved = transcript([1020, "Call Onna"], [1020, "Onna knows"], [3000, "Goodbye"]);
  assert.deepEqual(said(withLines(older, moved, first)), [
    [1000, "Call Onna"],
    [1000, "Onna knows"],
    [3000, "Goodbye"],
  ]);
  // It is not the one that begins where it did.
  const fewer = transcript([1000, "Onna knows"], [3000, "Bye"]);
  assert.deepEqual(said(withLines(older, fewer, first)), said(older));
  const swapped = transcript([1000, "Onna knows"], [1000, "Call Onna"], [3000, "Bye"]);
  assert.deepEqual(said(withLines(older, swapped, first)), said(older));
  // A line that begins alone is the same one, whatever it says now.
  assert.equal(withLines(older, moved, last), moved);
  assert.equal(withLines(older, moved, []), moved);
});
