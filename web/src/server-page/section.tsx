import type { ComponentChildren, RefObject } from "preact";
import { useRef, useState } from "preact/hooks";
import { Icon } from "../icon.tsx";
import { ask, NoAnswer, Refused } from "../server.ts";

/** What each part of the page is given. */
export interface Part {
  /** Counts what this page has changed, because one part's action shows up in another. */
  changes: number;
  onChange: () => void;
}

interface Properties {
  title: string;
  /** What has just happened. Read out when it changes. */
  said?: string | null;
  /** Takes the focus when the button that had it goes away. */
  heading?: RefObject<HTMLHeadingElement | null>;
  children: ComponentChildren;
}

export function Section({ title, said, heading, children }: Properties) {
  return (
    <section>
      <div>
        <h2 ref={heading} tabIndex={-1}>
          {title}
        </h2>
        <p role="status">{said}</p>
      </div>
      {children}
    </section>
  );
}

/** For an answer nobody planned for, where the rest of the page still works. */
export function Problem({ children, askAgain }: { children: string; askAgain?: () => void }) {
  return (
    <>
      <p role="alert" class="state">
        <Icon name="alert" />
        {children} Your server ran into a problem. Its log has the details.
      </p>
      {askAgain && (
        <button type="button" class="button" onClick={askAgain}>
          Try again
        </button>
      )}
    </>
  );
}

/** What the server itself says about something that went wrong. It is only for whoever looks for it. */
export function Details({ children }: { children: string }) {
  return (
    <details>
      <summary>What went wrong</summary>
      <code>{children}</code>
    </details>
  );
}

const FEW = 3;

/** The first few of a long list, and the button that shows the rest. */
export function useFew<T>(all: T[], name: string): [shown: T[], more: ComponentChildren] {
  const [showsAll, setShowsAll] = useState(false);
  // A button for one more would take the room of that one.
  if (showsAll || all.length <= FEW + 1) return [all, null];
  return [
    all.slice(0, FEW),
    <button type="button" class="button" onClick={() => setShowsAll(true)}>
      Show all {all.length} {name}
    </button>,
  ];
}

type Outcome<T> = { state: "done"; value: T } | { state: "refused"; code: string } | { state: "no answer" };

/** Sends one change at a time, however often its button is pressed. */
export function useAction() {
  const isBusy = useRef(false);
  const [problem, setProblem] = useState<string | null>(null);

  async function act<T>(method: "POST" | "DELETE", path: string): Promise<Outcome<T> | null> {
    if (isBusy.current) return null;
    isBusy.current = true;
    setProblem(null);
    try {
      return { state: "done", value: await ask<T>(path, { method }) };
    } catch (error) {
      if (error instanceof Refused) return { state: "refused", code: error.code };
      // The page says at its top that the server is away.
      if (error instanceof NoAnswer) return { state: "no answer" };
      throw error;
    } finally {
      isBusy.current = false;
    }
  }
  return { act, problem, setProblem };
}
