/**
 * Where in the app somebody is, which is what the address says: `/recordings/<id>?q=<search>&t=<milliseconds>`,
 * or `/server`.
 */

import { Store } from "./store.ts";

interface Address {
  /** The page about the server itself. It has nothing else in its address. */
  isServer: boolean;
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
  /** The id of the link they left it by, once they have gone back to it. */
  link: string | null;
  /** The recording they came from, and the whole address of that place. */
  from: string | null;
  left: string | null;
  /**
   * The question whose answer this is, or whose answer led to this recording. Not in the address, so that a
   * page loaded again, or a link from somewhere else, never asks the model.
   */
  question: string | null;
  /** Whether it starts to play at `at`. Not in the address, so that a page loaded again stays quiet. */
  plays: boolean;
  /** Counts the moves, because somebody can open the same thing twice. Typing a search is no move. */
  visit: number;
}

/** What the browser's history keeps with each step. */
interface Step {
  /** What `nameOf` calls the step before it. */
  before?: string;
  scrolled?: number;
  link?: string | null;
  question?: string | null;
  /** The long lists that somebody has opened there. */
  opened?: string[];
}

const step = (): Step => history.state ?? {};
const keep = (more: Step) => history.replaceState({ ...step(), ...more }, "");

export const place = new Store<Place>({
  ...read(),
  by: "address",
  scrolled: 0,
  link: null,
  from: null,
  left: null,
  question: null,
  plays: false,
  visit: 0,
});

function read(): Address {
  const parameters = new URLSearchParams(location.search);
  const at = parameters.get("t");
  return {
    isServer: location.pathname === "/server",
    recording: location.pathname.match(/^\/recordings\/([^/]+)$/)?.[1] ?? null,
    query: parameters.get("q") ?? "",
    at: at !== null && /^\d{1,12}$/.test(at) ? Number(at) : null,
  };
}

export function address({
  isServer = false,
  recording = null,
  query = "",
  at = null,
}: Partial<Address>): string {
  if (isServer) return "/server";
  const parameters = new URLSearchParams();
  if (query) parameters.set("q", query);
  if (at !== null) parameters.set("t", String(at));
  const search = parameters.size ? `?${parameters}` : "";
  return `${recording ? `/recordings/${encodeURIComponent(recording)}` : "/"}${search}`;
}

export type Target = Partial<Address> & { question?: string | null };

/** Tells an answer from the search for the same words, which has the same address. */
function nameOf(target: Target): string {
  return JSON.stringify([address(target), target.question ?? null]);
}

/** `link` is the id of what they pressed. */
export function open(
  to: Target,
  { link = null, plays = false }: { link?: string | null; plays?: boolean } = {},
): void {
  keep({ scrolled: scrollY, link });
  const next: Step = { before: nameOf(place.value), question: to.question ?? null };
  history.pushState(next, "", address(to));
  move("press", next, plays);
}

/** Has a long list show all of itself when somebody comes back to it. */
export function keepOpened(list: string): void {
  keep({ opened: [...(step().opened ?? []), list] });
}

export function wasOpened(list: string): boolean {
  return step().opened?.includes(list) ?? false;
}

/** Changes the search in the address without a step for the back button at every letter. */
export function searchFor(query: string): void {
  const { recording, at } = place.value;
  history.replaceState(history.state, "", address({ recording, query, at }));
  place.set({ ...place.value, query });
}

/**
 * From a recording to the answer that led to it, and otherwise to the list. By the browser's own history
 * when that is what they came from, so that its back button agrees. Beside the list, on a wide page, they
 * can also come from another recording.
 */
export function goBack(): void {
  const { recording, query, question } = place.value;
  const to = { query, question: recording ? question : null };
  if (step().before === nameOf(to)) history.back();
  else open(to);
}

/** Back to what they were looking at when they opened the server's page, or to the list. */
export function leaveServer(): void {
  if (step().before) history.back();
  else open({});
}

function move(by: Place["by"], { scrolled = 0, link = null, question = null }: Step, plays = false): void {
  const { recording, visit } = place.value;
  const left = address(place.value);
  place.set({ ...read(), question, by, scrolled, link, from: recording, left, plays, visit: visit + 1 });
}

// The browser would scroll before the page it scrolls has been drawn.
history.scrollRestoration = "manual";
addEventListener("popstate", () => move("history", step()));
