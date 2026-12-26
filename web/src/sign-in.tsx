import { useEffect, useRef, useState } from "preact/hooks";
import { Mark } from "./icon.tsx";
import { away, Refused, signIn } from "./server.ts";
import { useStore } from "./store.ts";
import { browserName } from "./text.ts";
import { Unreachable } from "./unreachable.tsx";

const PROBLEMS: Record<string, string> = {
  code_invalid: "That code didn't work. A code works once, within 10 minutes. Make a new one and try again.",
  too_many_attempts: "There were too many wrong codes. Make a new one on your server.",
  no_cookie: "This browser can't stay signed in at this address. Open your server's https address instead.",
  other_site: "This browser can't sign in at this address. Open your server's https address instead.",
};

/**
 * Whether the browser keeps the kind of cookie a session needs. Safari doesn't over plain http, not even
 * on the server's own computer, and a code would be used up before anyone found out.
 */
function keepsCookies(): boolean {
  const cookie = "__Host-try=1; Path=/; Secure; SameSite=Strict";
  // biome-ignore lint/suspicious/noDocumentCookie: the Cookie Store API is not in every browser.
  document.cookie = cookie;
  const kept = document.cookie.includes("__Host-try=1");
  // biome-ignore lint/suspicious/noDocumentCookie: as above.
  document.cookie = `${cookie}; Max-Age=0`;
  return kept;
}

/** A code, also out of the whole link that the pair command prints. */
function codeIn(typed: string): string {
  return typed.trim().match(/[?&]code=([^&#\s]+)/)?.[1] ?? typed.replace(/\s/g, "");
}

export function SignIn({ ended }: { ended: boolean }) {
  const [problem, setProblem] = useState<string | null>(null);
  const [isAsking, setAsking] = useState(false);
  const field = useRef<HTMLInputElement>(null);
  const isAway = useStore(away);

  useEffect(() => {
    document.title = "Sign in";
    field.current?.focus();
  }, []);

  async function submit(event: Event): Promise<void> {
    event.preventDefault();
    const code = codeIn(field.current?.value ?? "");
    if (!code || isAsking) return field.current?.focus();
    if (!keepsCookies()) return setProblem("no_cookie");
    setAsking(true);
    try {
      await signIn(code, browserName(navigator.userAgent, navigator.maxTouchPoints));
    } catch (error) {
      setAsking(false);
      setProblem(error instanceof Refused ? error.code : null);
      field.current?.select();
    }
  }

  return (
    <>
      <header>
        <Mark />
      </header>
      <main class="sign-in">
        <h1>Sign in to your server</h1>
        {ended && (
          <p>
            You were signed out here. This browser's access was revoked, or nobody had used it for 90 days.
          </p>
        )}
        {isAway && <Unreachable />}
        <div class="step">
          <p>On the computer your server is on, run this in the server's folder. It prints a code.</p>
          <code>docker compose exec api openlimitless pair</code>
        </div>
        <form onSubmit={submit}>
          <label for="code">Code</label>
          <input
            id="code"
            ref={field}
            name="code"
            autocomplete="off"
            autocapitalize="off"
            autocorrect="off"
            spellcheck={false}
            aria-describedby={problem ? "problem" : undefined}
            aria-invalid={problem !== null}
          />
          {problem && (
            <p id="problem" role="alert">
              {PROBLEMS[problem] ?? "Your server ran into a problem. Its log has the details."}
            </p>
          )}
          <button type="submit" class="button primary">
            {isAsking ? "Signing in" : "Sign in"}
          </button>
        </form>
      </main>
    </>
  );
}
