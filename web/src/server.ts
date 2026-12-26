/** Asks the server. Its answers are described in docs/api/openapi.yaml. */

import { useCallback, useEffect, useState } from "preact/hooks";
import { Store, useStore } from "./store.ts";

export interface Me {
  device: { id: string; name: string };
  server: { id: string; name: string };
}

export interface Recording {
  id: string;
  first_page: number;
  last_page: number;
  started_at: string | null;
  duration_ms: number;
  has_encrypted_audio: boolean;
  transcript_status: "none" | "queued" | "running" | "ready" | "failed";
}

export interface Word {
  w: string;
  s: number;
  e: number;
}

export interface Segment {
  start_ms: number;
  end_ms: number;
  text: string;
  words: Word[];
}

export interface Transcript {
  status: "queued" | "running" | "ready" | "failed";
  language: string | null;
  segments: Segment[];
}

export interface Match {
  start_ms: number;
  end_ms: number;
  text: string;
}

export interface Result {
  recording: Recording;
  snippet: string;
  matches: Match[];
}

/** The server answered, and the answer is no. */
export class Refused extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, code: string) {
    super(code);
    this.status = status;
    this.code = code;
  }
}

/** Nobody answered, or only a proxy did. */
export class NoAnswer extends Error {}

export type Session =
  | { state: "asking" }
  | { state: "in"; me: Me }
  /** `ended` when it was not this browser that signed out. */
  | { state: "out"; ended: boolean };

export const session = new Store<Session>({ state: "asking" });

/** Whether the server is out of reach. Whoever waits for an answer asks again once this is false. */
export const away = new Store(false);

interface Question {
  method?: "GET" | "POST" | "DELETE";
  body?: unknown;
  signal?: AbortSignal;
}

export async function ask<T>(path: string, { method = "GET", body, signal }: Question = {}): Promise<T> {
  let answer: Response;
  try {
    answer = await fetch(path, {
      method,
      signal: signal ?? null,
      ...(body !== undefined && {
        body: JSON.stringify(body),
        headers: { "Content-Type": "application/json" },
      }),
    });
  } catch (error) {
    signal?.throwIfAborted();
    away.set(true);
    throw new NoAnswer("no answer", { cause: error });
  }
  // 503 is the server without its database. The other two are a proxy without the server.
  if ([502, 503, 504].includes(answer.status)) {
    away.set(true);
    throw new NoAnswer(`${answer.status}`);
  }
  if (answer.status === 204) {
    away.set(false);
    return undefined as T;
  }
  const said = await answer.json().catch(() => null);
  signal?.throwIfAborted();
  // The connection can break between the first line of an answer and its end.
  if (answer.ok && said === null) {
    away.set(true);
    throw new NoAnswer("cut off");
  }
  away.set(false);
  if (answer.ok) return said;
  const refused = new Refused(answer.status, said?.error?.code ?? "unknown");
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

/** Who is signed in. Says nothing when the server is away, because `away` already does. */
export async function openSession(): Promise<void> {
  try {
    signedIn(await ask<Me>("/v1/me"));
  } catch (error) {
    if (!(error instanceof Refused || error instanceof NoAnswer)) throw error;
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

/**
 * The answer to one question, asked again when the server is back or `about` changes. The last answer stays
 * while a new one is on its way, so give a component that shows different things a `key`.
 */
export function useAnswer<T>(path: string | null, about: unknown = null): [Answer<T>, askAgain: () => void] {
  const [answer, setAnswer] = useState<Answer<T>>({ state: "asking" });
  const [times, setTimes] = useState(0);
  const isAway = useStore(away);
  // `about` and `times` are here only to ask again.
  useEffect(() => {
    if (path === null || isAway) return;
    const leaving = new AbortController();
    ask<T>(path, { signal: leaving.signal }).then(
      (value) => setAnswer({ state: "ready", value }),
      (error) => {
        if (error instanceof Refused) setAnswer({ state: "refused", error });
      },
    );
    return () => leaving.abort();
  }, [path, isAway, about, times]);
  return [answer, useCallback(() => setTimes((times) => times + 1), [])];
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
