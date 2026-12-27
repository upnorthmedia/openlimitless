/** Times and lengths in the words that DESIGN.md gives them. */

const MINUTE = 60;
const HOUR = 60 * MINUTE;

/** A place in a recording, such as 0:48. A recording of an hour or more shows hours at every place. */
export function clock(milliseconds: number, lengthMs: number): string {
  const seconds = Math.floor(milliseconds / 1000);
  const two = (value: number) => String(value).padStart(2, "0");
  const minutes = Math.floor((seconds % HOUR) / MINUTE);
  // The player counts whole seconds, so what lasts a moment less than an hour ends there at 1:00:00.
  if (Math.round(lengthMs / 1000) < HOUR) return `${minutes}:${two(seconds % MINUTE)}`;
  return `${Math.floor(seconds / HOUR)}:${two(minutes)}:${two(seconds % MINUTE)}`;
}

/** How long a recording is, such as 2 min, 56 sec. */
export function length(milliseconds: number): string {
  const seconds = Math.round(milliseconds / 1000);
  const parts: [number, string][] =
    seconds < HOUR
      ? [
          [Math.floor(seconds / MINUTE), "min"],
          [seconds % MINUTE, "sec"],
        ]
      : [
          [Math.floor(seconds / HOUR), "hr"],
          [Math.floor((seconds % HOUR) / MINUTE), "min"],
        ];
  const said = parts.filter(([count]) => count > 0).map(([count, unit]) => `${count} ${unit}`);
  return said.join(", ") || "0 sec";
}

/** Today, Yesterday or the full date, in the reader's own time zone. */
export function day(time: Date, now = new Date()): string {
  const isDaysAgo = (days: number) =>
    time.toDateString() === new Date(now.getFullYear(), now.getMonth(), now.getDate() - days).toDateString();
  if (isDaysAgo(0)) return "Today";
  if (isDaysAgo(1)) return "Yesterday";
  return time.toLocaleDateString(undefined, { dateStyle: "full" });
}

export function timeOfDay(time: Date): string {
  return time.toLocaleTimeString(undefined, { timeStyle: "short" });
}

/** When something happened, to end a sentence with: today at 9:05 AM, or Dec 24, 2026, 9:04 AM. */
export function moment(time: Date, now = new Date()): string {
  const name = day(time, now);
  if (name === "Today" || name === "Yesterday") return `${name.toLowerCase()} at ${timeOfDay(time)}`;
  // Asked for both at once, browsers put different words between them.
  return `${time.toLocaleDateString(undefined, { dateStyle: "medium" })}, ${timeOfDay(time)}`;
}

/** How much room something takes, such as 68.4 MB, counted as a computer's own disk settings count it. */
export function size(bytes: number): string {
  const units = ["kilobyte", "megabyte", "gigabyte", "terabyte"];
  let value = Math.ceil(bytes / 1000);
  let unit = 0;
  // From 999.5 on, three digits would round up to 1,000.
  while (value >= 999.5 && unit < units.length - 1) {
    value /= 1000;
    unit++;
  }
  return value.toLocaleString(undefined, { style: "unit", unit: units[unit], maximumSignificantDigits: 3 });
}

/** As the first words of a sentence, or as words that stand alone. */
export function capital(words: string): string {
  return words.charAt(0).toLocaleUpperCase() + words.slice(1);
}

/** When something was said, such as 6:15 PM. Null without a date, and undefined from an older server. */
export function whenSaid({ said_at }: { said_at?: string | null }): string | null {
  return said_at ? timeOfDay(new Date(said_at)) : null;
}

/** Beside what was said: when that was, or how far into the recording if nobody knows. */
export function momentOf(said: { start_ms: number; said_at?: string | null }, lengthMs: number): string {
  return whenSaid(said) ?? clock(said.start_ms, lengthMs);
}

/** What a device list should call this browser, such as Safari on iPhone. */
export function browserName(agent: string, touchPoints: number): string {
  // The order matters: Edge also says Chrome, and Chrome also says Safari.
  const browsers = { Edg: "Edge", OPR: "Opera", Firefox: "Firefox", FxiOS: "Firefox", CriOS: "Chrome" };
  const last = { Chrome: "Chrome", Safari: "Safari" };
  const systems = {
    iPhone: "iPhone",
    iPad: "iPad",
    Android: "Android",
    CrOS: "Chromebook",
    Windows: "Windows",
  };
  const find = (names: Record<string, string>) =>
    Object.entries(names).find(([mark]) => agent.includes(mark))?.[1];
  const browser = find(browsers) ?? find(last) ?? "Browser";
  // An iPad says it is a Mac, and no Mac has a touch screen.
  const mac = agent.includes("Macintosh") ? (touchPoints > 1 ? "iPad" : "Mac") : undefined;
  const system = find(systems) ?? mac ?? (agent.includes("Linux") ? "Linux" : undefined);
  return system ? `${browser} on ${system}` : browser;
}

/** The time is what people remember a conversation by. Without one, the pendant's own number has to do. */
export function nameOf({
  started_at,
  first_page,
}: {
  started_at: string | null;
  first_page: number;
}): string {
  return started_at ? timeOfDay(new Date(started_at)) : `Recording ${first_page}`;
}

/** Which recording this is, where no heading says its day. */
export function fullNameOf(recording: { started_at: string | null; first_page: number }): string {
  const { started_at } = recording;
  return started_at ? `${day(new Date(started_at))}, ${nameOf(recording)}` : nameOf(recording);
}

/** A count and its word, such as 1 recording or 2,140 recordings. */
export function counted(count: number, word: string, words = `${word}s`): string {
  return count === 1 ? `1 ${word}` : `${count.toLocaleString()} ${words}`;
}

export function recordings(count: number): string {
  return counted(count, "recording");
}
