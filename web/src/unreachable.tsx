import type { ComponentChildren } from "preact";
import { Icon } from "./icon.tsx";
import { openSession, useEvery } from "./server.ts";

/** Shown once, where it can be seen, and what was loaded before stays. */
export function Unreachable({ children }: { children?: ComponentChildren }) {
  // Any answer ends it, and then everything that waits for the server asks again.
  useEvery(5, openSession);
  return (
    <div role="alert" class="card">
      <h2>
        <Icon name="alert" />
        Server not reachable
      </h2>
      <p class="secondary">
        Check that your server is on and that you're on the same private network. This page keeps trying.
      </p>
      {children}
    </div>
  );
}
