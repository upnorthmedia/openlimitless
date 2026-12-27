/** Questions for the server's language model, and what became of them. */

import { companyOf, isAllowed } from "./permission.ts";
import { type AskAnswer, ask, NoAnswer, Refused, refreshMe, session } from "./server.ts";
import { Store } from "./store.ts";

export type Asked =
  | { state: "asking" }
  /** It would go to the company at this host, which nobody here has allowed. Nothing was sent. */
  | { state: "needs-permission"; host: string }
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

const TOO_OLD = "Your server is too old to say who gets your words. Upgrade it, then try again.";

let leaving = new AbortController();

/**
 * Only for somebody who pressed something that says so. It first finds out who would get the question,
 * because the server's settings can name another company since the page was loaded.
 */
export async function askModel(question: string): Promise<void> {
  if (questions.value.get(question)?.state === "asking") return;
  const { signal } = leaving;
  const now = (asked: Asked) => {
    if (!signal.aborted) questions.set(new Map(questions.value).set(question, asked));
  };
  now({ state: "asking" });
  try {
    const company = companyOf(await refreshMe(signal));
    if (company === undefined) throw new Refused(424, "too_old", TOO_OLD);
    if (company !== null && !isAllowed(company)) return now({ state: "needs-permission", host: company });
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
