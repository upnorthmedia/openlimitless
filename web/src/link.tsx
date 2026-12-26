import type { ComponentChildren } from "preact";
import { useEffect, useRef } from "preact/hooks";
import { address, open, place, type Target } from "./place.ts";

interface Properties {
  to: Target;
  class?: string;
  isCurrent?: boolean;
  /** Plays the moment it leads to. */
  plays?: boolean;
  /** Happens before it opens, but not when it opens in a new tab. */
  onOpen?: () => void;
  /** Gives the focus back to the link when somebody has left by it and returns. */
  id?: string;
  children: ComponentChildren;
}

/** A real link, so that it can be opened in a new tab or copied. */
export function Link({ to, isCurrent = false, plays = false, onOpen, id, children, ...rest }: Properties) {
  const link = useRef<HTMLAnchorElement>(null);
  useEffect(() => {
    // It can be drawn long after the rest of its page, and by then they may have gone on by themselves.
    if (id && id === place.value.link && document.activeElement?.matches("body, h1")) link.current?.focus();
  }, []);
  function follow(event: MouseEvent): void {
    if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    onOpen?.();
    open(to, { link: id, plays });
  }
  return (
    <a
      {...rest}
      id={id}
      ref={link}
      href={address(to)}
      data-recording={to.recording}
      aria-current={isCurrent ? "page" : undefined}
      onClick={follow}
    >
      {children}
    </a>
  );
}
