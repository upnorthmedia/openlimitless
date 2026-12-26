/** Where in the app somebody is, which is what the address says: `/recordings/<id>?q=<search>&t=<milliseconds>`. */

import { Store } from "./store.ts";

interface Address {
  recording: string | null;
  query: string;
  /** Where in the recording to be, in milliseconds. */
  at: number | null;
}

export interface Place extends Address {
  /** How they got here: by the address alone, by something they pressed, or by going back or forward. */
  by: "address" | "press" | "history";
  /** How far down the page was when they left it. */
  scrolled: number;
  /** The recording they came from. */
  from: string | null;
  /** Whether it starts to play at `at`. Not in the address, so that a page loaded again stays quiet. */
  plays: boolean;
  /** Counts the moves, because somebody can open the same thing twice. Typing a search is no move. */
  visit: number;
}

export const place = new Store<Place>({
  ...read(),
  by: "address",
  scrolled: 0,
  from: null,
  plays: false,
  visit: 0,
});

function read(): Address {
  const parameters = new URLSearchParams(location.search);
  const at = parameters.get("t");
  return {
    recording: location.pathname.match(/^\/recordings\/([^/]+)$/)?.[1] ?? null,
    query: parameters.get("q") ?? "",
    at: at !== null && /^\d{1,12}$/.test(at) ? Number(at) : null,
  };
}

export function address({ recording = null, query = "", at = null }: Partial<Address>): string {
  const parameters = new URLSearchParams();
  if (query) parameters.set("q", query);
  if (at !== null) parameters.set("t", String(at));
  const search = parameters.size ? `?${parameters}` : "";
  return `${recording ? `/recordings/${encodeURIComponent(recording)}` : "/"}${search}`;
}

export function open(to: Partial<Address>, plays = false): void {
  history.replaceState({ ...history.state, scrolled: scrollY }, "");
  history.pushState({ before: address(place.value) }, "", address(to));
  move("press", 0, plays);
}

/** Changes the search in the address without a step for the back button at every letter. */
export function searchFor(query: string): void {
  const { recording, at } = place.value;
  history.replaceState(history.state, "", address({ recording, query, at }));
  place.set({ ...place.value, query });
}

/**
 * To the list, by the browser's own history when the list is what they came from, so that its back button
 * agrees. Beside the list, on a wide page, they can also come from another recording.
 */
export function leaveRecording(): void {
  const { query } = place.value;
  if (history.state?.before === address({ query })) history.back();
  else open({ query });
}

function move(by: Place["by"], scrolled: number, plays = false): void {
  const { recording, visit } = place.value;
  place.set({ ...read(), by, scrolled, from: recording, plays, visit: visit + 1 });
}

// The browser would scroll before the page it scrolls has been drawn.
history.scrollRestoration = "manual";
addEventListener("popstate", () => move("history", history.state?.scrolled ?? 0));
