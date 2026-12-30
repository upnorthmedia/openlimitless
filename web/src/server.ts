/** Asks the server. Its answers are described in docs/api/openapi.yaml. */

import { useCallback, useEffect, useRef, useState } from "preact/hooks";
import { Store, useStore } from "./store.ts";

export interface Me {
  device: { id: string; name: string };
  server: { id: string; name: string };
  /** Who is sent the words. Missing once the server went back to a version that doesn't say. */
  language_model?: { provider: "none" | "local" } | { provider: "hosted"; host: string };
}

export interface Recording {
  id: string;
  first_page: number;
  last_page: number;
  started_at: string | null;
  duration_ms: number;
  has_encrypted_audio: boolean;
  transcript_status: "none" | "queued" | "running" | "ready" | "failed";
  /** Null until its transcript is ready, and missing from a server older than this page. */
  has_words?: boolean | null;
  /** What it is about, in a few words. Null without a summary. */
  title: string | null;
}

export interface Word {
  w: string;
  s: number;
  e: number;
}

export interface Person {
  id: string;
  name: string;
}

/** Everyone who has a name, in name order. */
export interface People {
  people: Person[];
  /** Who of them the owner is, if they said so. */
  self_id: string | null;
}

export interface Speaker {
  /** Counts within one recording, from 1. */
  number: number;
  /** Null until somebody says who it is. */
  person: Person | null;
}

export interface Segment {
  start_ms: number;
  end_ms: number;
  /** When it was said. Null without a date, and missing from a server older than this page. */
  said_at?: string | null;
  /** The number of who said it. Null when the server can't tell. */
  speaker: number | null;
  text: string;
  words: Word[];
  /** What the server heard, if the owner corrected the line. The text and words are theirs then. */
  heard: string | null;
}

export interface Transcript {
  status: "queued" | "running" | "ready" | "failed";
  /** How far a newer one is, which takes the place of these words. Null when none is made. */
  again: "queued" | "running" | "failed" | null;
  language: string | null;
  segments: Segment[];
  /** Who spoke is worked out after the words. */
  speakers_status: "none" | "queued" | "ready" | "failed";
  /** In the order they first speak. */
  speakers: Speaker[];
  /** Whether the owner has said of single lines who said them. Then `speakers` can be empty again. */
  lines_named: boolean;
}

export interface ActionItem {
  text: string;
  start_ms: number;
  end_ms: number;
  said_at?: string | null;
}

/** Where a long recording turns to something else. */
export interface Chapter {
  title: string;
  start_ms: number;
  said_at?: string | null;
}

/** Written by the model that the server's owner chose. Without one, there is none. */
export interface Summary {
  status: "queued" | "running" | "ready" | "failed";
  /**
   * Both are null until it is ready, and when nothing was said. After a correction, those from before stay
   * until the new ones are ready.
   */
  title: string | null;
  summary: string | null;
  action_items: ActionItem[];
  /** In order. Empty for a short recording, and missing from a server older than this page. */
  chapters?: Chapter[];
}

/** What was corrected in an earlier transcript, and no longer fits the one there is now. */
export interface UnplacedCorrection {
  id: string;
  /** A title is that of a recording that has become part of this one. */
  kind: "words" | "title";
  start_ms: number;
  end_ms: number;
  said_at?: string | null;
  heard: string;
  corrected: string;
}

export interface Corrections {
  /** The title the model wrote, if the owner corrected it. */
  written_title: string | null;
  /** Earliest first. */
  unplaced: UnplacedCorrection[];
}

/** A recording with everything that is known of its words. */
export interface Opened {
  recording: Recording;
  transcript: Transcript;
  summary: Summary | null;
  corrections: Corrections;
}

/** Other words for a line that says something until now. */
export interface CorrectedLine {
  start_ms: number;
  /** Which it is of the lines that begin then, from 1. */
  number: number;
  /** How many lines begin then. The server corrects nothing once there are more or fewer. */
  count: number;
  was: string;
  text: string;
}

/** Where else the words that were wrong in one line are. */
export interface SameWords {
  words: { heard: string; corrected: string }[];
  lines: CorrectedLine[];
}

export interface Recap {
  /** Such as 2026-12-24, in the server's time zone. */
  day: string;
  status: "queued" | "ready" | "failed";
  text: string | null;
  /** The day's recordings that have a summary, earliest first. */
  recordings: Recording[];
  action_items: (ActionItem & { recording_id: string })[];
}

export interface Match {
  start_ms: number;
  end_ms: number;
  said_at?: string | null;
  text: string;
}

export interface Result {
  recording: Recording;
  snippet: string;
  matches: Match[];
}

/** A sentence of an answer, and where the words were said that it is based on. */
export interface Claim {
  text: string;
  /** Never empty. */
  citations: { recording: Recording; match: Match }[];
}

export interface AskAnswer {
  /** What somebody has to know about how it was looked for, also when nothing was found. */
  notice: string | null;
  /** Empty when nothing that was said answers the question. */
  claims: Claim[];
}

/** The server answered, and the answer is no. */
export class Refused extends Error {
  readonly status: number;
  readonly code: string;
  /** Why, in the server's own words. Written for people. */
  readonly reason: string;

  constructor(status: number, code: string, reason: string) {
    super(code);
    this.status = status;
    this.code = code;
    this.reason = reason;
  }
}

/** Nobody answered, or only a proxy did. */
export class NoAnswer extends Error {}

export type Session =
  | { state: "asking" }
  /** The first answer was not about signing in: the server has a problem, or a proxy does. */
  | { state: "refused" }
  | { state: "in"; me: Me }
  /** `ended` when it was not this browser that signed out. */
  | { state: "out"; ended: boolean };

export const session = new Store<Session>({ state: "asking" });

/** Whether the server is out of reach. Whoever waits for an answer asks again once this is false. */
export const away = new Store(false);

export interface Question {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  signal?: AbortSignal;
  /** How long its answer may take to begin, in milliseconds. */
  toBegin?: number;
}

/**
 * How long an answer may take to begin and then to end, in milliseconds. A computer that is asleep doesn't
 * refuse a request, so without a limit it would stay open. A long transcript takes a while on a slow line.
 */
const TO_BEGIN = 15_000;
const TO_END = 60_000;

/** Throws when there is no answer, or only a part of one. */
async function reach(path: string, { method = "GET", body, signal, toBegin = TO_BEGIN }: Question) {
  const late = new AbortController();
  let timer = setTimeout(() => late.abort(), toBegin);
  try {
    const answer = await fetch(path, {
      method,
      // Offline, Firefox can reuse a 401 from before sign-in. Only a fresh refusal ends the session.
      cache: "no-store",
      signal: signal ? AbortSignal.any([signal, late.signal]) : late.signal,
      ...(body !== undefined && {
        body: JSON.stringify(body),
        headers: { "Content-Type": "application/json" },
      }),
    });
    clearTimeout(timer);
    timer = setTimeout(() => late.abort(), TO_END);
    const { ok, status } = answer;
    // 503 is the server without its database. The other two are a proxy without the server.
    if ([502, 503, 504].includes(status)) throw new Error(`${status}`);
    if (status === 204) return { ok, status };
    const said = await answer.json().catch((error) => {
      // A proxy may refuse with a page. Any other answer that isn't JSON has broken off.
      if (ok || late.signal.aborted) throw error;
    });
    return { ok, status, said };
  } finally {
    clearTimeout(timer);
  }
}

export async function ask<T>(path: string, question: Question = {}): Promise<T> {
  const { signal } = question;
  const { ok, status, said } = await reach(path, question).catch((error) => {
    signal?.throwIfAborted();
    away.set(true);
    throw new NoAnswer("no answer", { cause: error });
  });
  signal?.throwIfAborted();
  away.set(false);
  if (ok) return said;
  const refused = new Refused(status, said?.error?.code ?? "unknown", said?.error?.message ?? "");
  if (refused.code === "token_invalid") signedOut(true);
  throw refused;
}

// Tells a browser that was never signed in from one whose session has ended. The cookie cannot be read here.
const REMEMBERED = "signed-in";
const otherTabs = new BroadcastChannel("session");
otherTabs.onmessage = () => session.set({ state: "out", ended: false });

function signedOut(refused: boolean): void {
  const ended = refused && localStorage.getItem(REMEMBERED) !== null;
  localStorage.removeItem(REMEMBERED);
  if (session.value.state !== "out") session.set({ state: "out", ended });
}

function signedIn(me: Me): void {
  localStorage.setItem(REMEMBERED, "yes");
  session.set({ state: "in", me });
}

/** Asks again who is signed in and what the server's settings say now. */
export async function refreshMe(signal: AbortSignal): Promise<Me> {
  const me = await ask<Me>("/v1/me", { signal });
  session.set({ state: "in", me });
  return me;
}

let opening: Promise<void> | null = null;

/** Who is signed in. Asks once at a time, or a late "no answer" would come after a newer answer. */
export function openSession(): Promise<void> {
  opening ??= askWho().finally(() => {
    opening = null;
  });
  return opening;
}

async function askWho(): Promise<void> {
  try {
    signedIn(await ask<Me>("/v1/me"));
  } catch (error) {
    // Without an answer there is nothing to add, because `away` says so.
    if (error instanceof NoAnswer) return;
    if (!(error instanceof Refused)) throw error;
    if (session.value.state === "asking") session.set({ state: "refused" });
  }
}

export async function signIn(code: string, name: string): Promise<void> {
  signedIn(await ask<Me>("/v1/session", { method: "POST", body: { code, device_name: name } }));
}

export async function signOut(): Promise<void> {
  await ask("/v1/session", { method: "DELETE" });
  signedOut(false);
  otherTabs.postMessage("signed out");
}

export type Answer<T> =
  { state: "asking" } | { state: "ready"; value: T } | { state: "refused"; error: Refused };

export type InTurn = <T>(doing: () => Promise<T>) => Promise<T>;

/**
 * Does one thing after the other. Two changes to one recording that are sent together can be answered in the
 * other order, and the older answer would then take the newer change off the page.
 */
export function useInTurn(): InTurn {
  const last = useRef<Promise<unknown>>(Promise.resolve());
  return useCallback((doing) => {
    const next = last.current.then(doing);
    last.current = next.catch(() => {});
    return next;
  }, []);
}

/**
 * The answer to one question, asked again when the server is back or `about` changes. The last answer stays
 * while a new one is on its way, so give a component that shows different things a `key`. `askAgain` waits
 * for an answer that is on its way: asking more often than the server answers would never get one, and that
 * answer can be older than what somebody has come back to see. `forgetOld` is for after a change: an answer
 * that is on its way then can be from before it, and would take it off the page.
 */
export function useAnswer<T>(
  path: string | null,
  about: unknown = null,
): [Answer<T>, askAgain: () => void, forgetOld: () => void] {
  const [answer, setAnswer] = useState<Answer<T>>({ state: "asking" });
  const [times, setTimes] = useState(0);
  const isAway = useStore(away);
  const onItsWay = useRef<AbortController | null>(null);
  const isAskedAgain = useRef(false);
  // `about` and `times` are here only to ask again.
  useEffect(() => {
    if (path === null || isAway) return;
    const leaving = new AbortController();
    onItsWay.current = leaving;
    isAskedAgain.current = false;
    ask<T>(path, { signal: leaving.signal })
      .then(
        (value) => setAnswer({ state: "ready", value }),
        (error) => {
          if (error instanceof Refused) setAnswer({ state: "refused", error });
        },
      )
      .finally(() => {
        if (leaving.signal.aborted) return;
        onItsWay.current = null;
        if (isAskedAgain.current) setTimes((times) => times + 1);
      });
    return () => leaving.abort();
  }, [path, isAway, about, times]);
  const askAgain = useCallback(() => {
    if (onItsWay.current) isAskedAgain.current = true;
    else setTimes((times) => times + 1);
  }, []);
  const forgetOld = useCallback(() => {
    if (!onItsWay.current) return;
    onItsWay.current.abort();
    setTimes((times) => times + 1);
  }, []);
  return [answer, askAgain, forgetOld];
}

/** Calls back every so often, but only while somebody can see the page, and at once when they return to it. */
export function useEvery(seconds: number, act: () => void): void {
  useEffect(() => {
    const visible = () => {
      if (document.visibilityState === "visible") act();
    };
    const timer = setInterval(visible, seconds * 1000);
    document.addEventListener("visibilitychange", visible);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", visible);
    };
  }, [seconds, act]);
}
