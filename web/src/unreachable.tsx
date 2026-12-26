import { useEffect } from "preact/hooks";
import { Message } from "./message.tsx";
import { openSession } from "./server.ts";

/** Shown once, at the top. What was loaded before stays under it. */
export function Unreachable() {
  // Any answer ends it, and then everything that waits for the server asks again.
  useEffect(() => {
    const timer = setInterval(openSession, 5000);
    return () => clearInterval(timer);
  }, []);
  return (
    <div role="alert">
      <Message icon="alert" title="Server not reachable">
        <p>
          Check that your server is on and that you're on the same private network. This page keeps trying.
        </p>
        <button type="button" class="button" onClick={() => openSession()}>
          Try again
        </button>
      </Message>
    </div>
  );
}
