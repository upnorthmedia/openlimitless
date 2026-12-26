/** Questions for the server's language model, and what became of them. */

import { type AskAnswer, ask, NoAnswer, Refused, session } from "./server.ts";
import { Store } from "./store.ts";

export type Asked =
  | { state: "asking" }
  | { state: "answered"; answer: AskAnswer }
  /** The server says why there is no answer. */
  | { state: "refused"; error: Refused }
  /** The server was gone before it answered. */
  | { state: "lost" };

/**
 * Every question that was asked since the page was loaded. An answer can take minutes and a hosted model
 * bills for each one, so a question goes on while another page is open, and coming back never asks it again.
 */
export const questions = new Store<ReadonlyMap<string, Asked>>(new Map());

/** The server gives the model 4 minutes, and then says why there is no answer. */
const TO_ANSWER = 5 * 60_000;

let leaving = new AbortController();

/** Only for somebody who pressed something that says so. */
export async function askModel(question: string): Promise<void> {
  if (questions.value.get(question)?.state === "asking") return;
  const { signal } = leaving;
  const now = (asked: Asked) => {
    if (!signal.aborted) questions.set(new Map(questions.value).set(question, asked));
  };
  now({ state: "asking" });
  try {
    const body = { question };
    const answer = await ask<AskAnswer>("/v1/ask", { method: "POST", body, signal, toBegin: TO_ANSWER });
    now({ state: "answered", answer });
  } catch (error) {
    if (error instanceof Refused) now({ state: "refused", error });
    else if (error instanceof NoAnswer) now({ state: "lost" });
    else if (!signal.aborted) throw error;
  }
}

// The next person to sign in here may be somebody else.
session.watch(() => {
  if (session.value.state !== "out") return;
  leaving.abort();
  leaving = new AbortController();
  questions.set(new Map());
});
