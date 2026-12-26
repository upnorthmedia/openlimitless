import type { ComponentChildren } from "preact";
import { address, open, type Target } from "./place.ts";

interface Properties {
  to: Target;
  class?: string;
  isCurrent?: boolean;
  /** Plays the moment it leads to. */
  plays?: boolean;
  /** Happens before it opens, but not when it opens in a new tab. */
  onOpen?: () => void;
  /** What to call it where its words need the ones around them. */
  "aria-label"?: string;
  children: ComponentChildren;
}

/** A real link, so that it can be opened in a new tab or copied. */
export function Link({ to, isCurrent = false, plays = false, onOpen, children, ...rest }: Properties) {
  function follow(event: MouseEvent): void {
    if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    onOpen?.();
    open(to, plays);
  }
  return (
    <a
      {...rest}
      href={address(to)}
      data-recording={to.recording}
      aria-current={isCurrent ? "page" : undefined}
      onClick={follow}
    >
      {children}
    </a>
  );
}
