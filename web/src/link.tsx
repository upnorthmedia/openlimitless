import type { ComponentChildren } from "preact";
import { address, open } from "./place.ts";

interface Properties {
  to: Parameters<typeof open>[0];
  class?: string;
  isCurrent?: boolean;
  /** Plays the moment it leads to. */
  plays?: boolean;
  children: ComponentChildren;
}

/** A real link, so that it can be opened in a new tab or copied. */
export function Link({ to, isCurrent = false, plays = false, children, ...rest }: Properties) {
  function follow(event: MouseEvent): void {
    if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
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
