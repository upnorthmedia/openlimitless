import type { ComponentChildren, RefObject } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import { Icon } from "../icon.tsx";
import { keepOpened, wasOpened } from "../place.ts";
import { ask, away, NoAnswer, Refused } from "../server.ts";
import { Store, useStore } from "../store.ts";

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
  /** What needs somebody here, for the top of the page. */
  trouble?: string | null;
  children: ComponentChildren;
}

/** What each part has said is wrong in it, by the part's title. */
const troubles = new Store<ReadonlyMap<string, string>>(new Map());

export function Section({ title, said, heading, trouble = null, children }: Properties) {
  useEffect(() => {
    if (!trouble) return;
    troubles.set(new Map(troubles.value).set(title, trouble));
    return () => troubles.set(new Map([...troubles.value].filter(([part]) => part !== title)));
  }, [title, trouble]);
  return (
    <section>
      <div>
        <h2 id={title} ref={heading} tabIndex={-1}>
          {title}
        </h2>
        <p role="status">{said}</p>
      </div>
      {children}
    </section>
  );
}

/** On a phone the part that needs somebody can be far down the page, so its trouble leads there from the top. */
export function Troubles() {
  const all = useStore(troubles);
  if (!all.size) return null;
  const goTo = (title: string) => {
    const heading = document.getElementById(title);
    heading?.scrollIntoView();
    heading?.focus({ preventScroll: true });
  };
  return (
    <ul class="troubles">
      {[...all].map(([title, trouble]) => (
        <li key={title} class="state">
          <Icon name="alert" />
          <button type="button" class="link" onClick={() => goTo(title)}>
            {trouble}
          </button>
        </li>
      ))}
    </ul>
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
      <summary>
        What went wrong
        <Icon name="down" />
      </summary>
      <code>{children}</code>
    </details>
  );
}

const FEW = 3;

/** The first few of a long list, and the button that shows the rest. `heading` is the one of their section. */
export function useFew<T>(
  all: T[],
  name: string,
  heading: RefObject<HTMLHeadingElement | null>,
): [shown: T[], more: ComponentChildren] {
  const [showsAll, setShowsAll] = useState(() => wasOpened(name));
  // A button for one more would take the room of that one.
  if (showsAll || all.length <= FEW + 1) return [all, null];
  const showAll = () => {
    setShowsAll(true);
    keepOpened(name);
    heading.current?.focus();
  };
  return [
    all.slice(0, FEW),
    <button type="button" class="button" onClick={showAll}>
      Show all {all.length} {name}
    </button>,
  ];
}

type Outcome<T> = { state: "done"; value: T } | { state: "refused"; code: string };

/** Sends one change at a time, however often its button is pressed. */
export function useAction() {
  const isBusy = useRef(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [unanswered, setUnanswered] = useState<string | null>(null);
  const isAway = useStore(away);
  useEffect(() => {
    // Every part asks again when the server is back, and then shows what has become of it.
    if (!isAway) setUnanswered(null);
  }, [isAway]);

  /** Null when nothing came of it: a press too many, or a server that doesn't answer. */
  async function act<T>(
    method: "POST" | "DELETE",
    path: string,
    means = "Try again when it's back.",
  ): Promise<Outcome<T> | null> {
    if (isBusy.current) return null;
    isBusy.current = true;
    setProblem(null);
    setUnanswered(null);
    try {
      return { state: "done", value: await ask<T>(path, { method }) };
    } catch (error) {
      if (error instanceof Refused) return { state: "refused", code: error.code };
      if (!(error instanceof NoAnswer)) throw error;
      setUnanswered(`Your server didn't answer. ${means}`);
      return null;
    } finally {
      isBusy.current = false;
    }
  }
  const silence = unanswered && (
    <p role="alert" class="state">
      <Icon name="alert" />
      {unanswered}
    </p>
  );
  return { act, problem, setProblem, silence };
}
