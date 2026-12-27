import assert from "node:assert/strict";
import { test } from "node:test";
import { browserName, clock, day, length, momentOf, size } from "./text.ts";

const [SECOND, MINUTE, HOUR] = [1000, 60_000, 3_600_000];

// DESIGN.md: "Start time, length" of a row such as "2 min, 56 sec", and the player's "0:48".
test("a length has its two largest units, as on the iPhone", () => {
  const said = [
    length(0),
    length(11_740),
    length(59_600),
    length(2 * MINUTE + 56 * SECOND),
    length(HOUR + 20 * SECOND),
    length(HOUR + 4 * MINUTE + 59 * SECOND),
  ];
  assert.deepEqual(said, ["0 sec", "12 sec", "1 min", "2 min, 56 sec", "1 hr", "1 hr, 4 min"]);
});

test("a time has hours wherever its recording has them", () => {
  assert.equal(clock(48_999, 3 * MINUTE), "0:48");
  assert.equal(clock(12 * MINUTE + 3 * SECOND, 59 * MINUTE), "12:03");
  assert.equal(clock(48_000, 2 * HOUR), "0:00:48");
  assert.equal(clock(HOUR, HOUR - 400), "1:00:00");
  assert.equal(clock(11 * HOUR + 2 * MINUTE + 9 * SECOND, 12 * HOUR), "11:02:09");
});

// The owner's ask: "actual times in our set timezone i.e. 6:15pm instead of 3:15:24".
test("a moment has the reader's own time, also when the clocks change", () => {
  process.env.TZ = "America/Chicago";
  const start_ms = 3 * HOUR + 15 * MINUTE + 24 * SECOND;
  const at = (said_at?: string | null) => momentOf({ start_ms, said_at }, 4 * HOUR);
  // With or without PM, as this computer's language writes it.
  assert.match(at("2026-12-26T00:15:24Z"), /^(0?6|18)[:.]15(?![:.])/);
  // Summer time began on March 14, 2027, and nothing was said there between 2 and 3 o'clock.
  assert.match(at("2027-03-14T07:59:59Z"), /^0?1[:.]59(?![:.])/);
  assert.match(at("2027-03-14T08:00:00Z"), /^0?3[:.]00(?![:.])/);
  // A recording without a date, and a server from before it said when.
  assert.deepEqual([at(null), at()], ["3:15:24", "3:15:24"]);
});

// DESIGN.md: "Rows are grouped by day: Today, Yesterday, then the full date."
test("days are the reader's own, also when the clocks change", () => {
  process.env.TZ = "America/Chicago";
  // The day before had 23 hours there, because summer time began on March 14.
  const now = new Date("2027-03-15T00:30:00-05:00");
  assert.equal(day(new Date("2027-03-15T00:00:00-05:00"), now), "Today");
  assert.equal(day(new Date("2027-03-14T23:59:00-05:00"), now), "Yesterday");
  assert.equal(day(new Date("2027-03-14T00:00:00-06:00"), now), "Yesterday");
  // Written as this computer's language does.
  assert.match(day(new Date("2027-03-13T23:59:00-06:00"), now), /13.*2027|2027.*13/);
});

// The Server page's brief: "storage used by pages, audio and the database".
test("a size has the largest unit it fills, and never 1,000 of one", () => {
  // Written as this computer's language does, such as 68,4 Mo.
  const said = (amount: number, unit: string) => amount.toLocaleString(undefined, { style: "unit", unit });
  assert.equal(size(0), said(0, "kilobyte"));
  assert.equal(size(1), said(1, "kilobyte"));
  assert.equal(size(68_420_000), said(68.4, "megabyte"));
  assert.equal(size(999_700_000), said(1, "gigabyte"));
  assert.equal(size(5_830_000_000_000), said(5.83, "terabyte"));
});

// The web app's brief: a session is "tied to a device row that devices revoke can end", so its name has to be known.
test("a browser is called what its owner calls it", () => {
  const webkit = "AppleWebKit/605.1.15 (KHTML, like Gecko)";
  const mac = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)";
  const iphone = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X)";
  const chrome = "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/159.0.0.0";
  const names: [string, number, string][] = [
    [`${mac} ${webkit} Version/27.0 Safari/605.1.15`, 0, "Safari on Mac"],
    [`${mac} ${webkit} Version/27.0 Safari/605.1.15`, 5, "Safari on iPad"],
    [`${iphone} ${webkit} Version/27.0 Mobile/15E148 Safari/604.1`, 5, "Safari on iPhone"],
    [`${iphone} ${webkit} CriOS/159.0.0.0 Mobile/15E148 Safari/604.1`, 5, "Chrome on iPhone"],
    [`${iphone} ${webkit} FxiOS/162.0 Mobile/15E148 Safari/605.1.15`, 5, "Firefox on iPhone"],
    [`Mozilla/5.0 (Windows NT 10.0; Win64; x64) ${chrome} Safari/537.36`, 0, "Chrome on Windows"],
    [`Mozilla/5.0 (Windows NT 10.0; Win64; x64) ${chrome} Safari/537.36 Edg/159.0.0.0`, 0, "Edge on Windows"],
    [`Mozilla/5.0 (Linux; Android 10; K) ${chrome} Mobile Safari/537.36`, 5, "Chrome on Android"],
    ["Mozilla/5.0 (X11; Linux x86_64; rv:162.0) Gecko/20100101 Firefox/162.0", 0, "Firefox on Linux"],
    ["something else", 0, "Browser"],
  ];
  for (const [agent, touchPoints, name] of names) assert.equal(browserName(agent, touchPoints), name);
});
