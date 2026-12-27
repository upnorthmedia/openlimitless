/** Which company may get the questions asked in this browser. */

import { type Me, session } from "./server.ts";
import { Store } from "./store.ts";

const ALLOWED = "questions-go-to";

/** The host name of the one company that somebody here said yes to. */
export const allowed = new Store(localStorage.getItem(ALLOWED));

const read = () => allowed.set(localStorage.getItem(ALLOWED));
addEventListener("storage", read);

export function allow(host: string): void {
  localStorage.setItem(ALLOWED, host);
  read();
}

export function takeBack(): void {
  localStorage.removeItem(ALLOWED);
  read();
}

/** Asks the browser and not the page, because the yes can have been taken back in another tab a moment ago. */
export function isAllowed(host: string): boolean {
  read();
  return allowed.value === host;
}

/** The company that the server would send a question to. Null when there is none, undefined when it doesn't say. */
export function companyOf({ language_model: model }: Me): string | null | undefined {
  return model && (model.provider === "hosted" ? model.host : null);
}

// The next person to sign in here may be somebody else.
session.watch(() => {
  if (session.value.state === "out") takeBack();
});
