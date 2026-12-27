import type { ComponentChildren } from "preact";
import { Icon, type IconName } from "./icon.tsx";
import { away } from "./server.ts";
import { useStore } from "./store.ts";

/** What happened, then what still works or what to do. */
export function Message({
  icon,
  title,
  children,
}: {
  icon: IconName;
  title: ComponentChildren;
  children?: ComponentChildren;
}) {
  return (
    <div class="message">
      <Icon name={icon} />
      <h2>{title}</h2>
      {children}
    </div>
  );
}

/** Hidden for a moment, so that a quick answer doesn't flash it. Nothing is on its way from a server that is away. */
export function Waiting({ children }: { children: string }) {
  if (useStore(away)) return null;
  return (
    <p class="waiting secondary" role="status">
      {children}
    </p>
  );
}

/** For an answer nobody planned for. */
export function ServerProblem({ title, askAgain }: { title: string; askAgain: () => void }) {
  return (
    <Message icon="alert" title={title}>
      <p>Your server ran into a problem. Its log has the details.</p>
      <button type="button" class="button" onClick={askAgain}>
        Try again
      </button>
    </Message>
  );
}
