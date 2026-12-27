import { useEffect, useRef } from "preact/hooks";
import { Problem, useAction } from "./section.tsx";

interface Properties {
  id: string;
  name: string;
  /** Its list at the server, such as "/v1/devices". */
  list: string;
  /** What the question's buttons call it. */
  kind: "device" | "tool";
  /** One line for the row. */
  about: string;
  /** What is known about it, for the question. */
  facts: string[];
  /** What it can't do afterwards, and what stays. */
  means: string;
  /** False for what somebody can't revoke here. */
  canRevoke?: boolean;
  isAsked: boolean;
  ask: (isAsked: boolean) => void;
  /** Called when it has no access any more. */
  settle: () => void;
}

/** A row for something that has access. Its button turns the row into the question. */
export function Revocable(properties: Properties) {
  const { id, name, list, kind, about, facts, means, canRevoke = true, isAsked, ask, settle } = properties;
  const { act, problem, setProblem, silence } = useAction();
  const button = useRef<HTMLButtonElement>(null);
  const keep = useRef<HTMLButtonElement>(null);
  const isKept = useRef(false);
  useEffect(() => {
    if (isAsked) keep.current?.focus();
    // Not after it was revoked, when this button is about to go too.
    else if (isKept.current) button.current?.focus();
    isKept.current = false;
  }, [isAsked]);
  const leave = () => {
    isKept.current = true;
    ask(false);
  };
  async function revoke(): Promise<void> {
    const unsure = `${name} may still have access.`;
    const outcome = await act("DELETE", `${list}/${encodeURIComponent(id)}`, unsure);
    if (!outcome) return;
    // Not found is what it says of one that somebody else has revoked.
    if (outcome.state === "done" || outcome.code === "not_found") settle();
    else setProblem(`${name} still has access.`);
  }

  if (isAsked)
    return (
      // biome-ignore lint/a11y/useSemanticElements: a fieldset is for the fields of a form.
      <div
        class="item confirm"
        role="group"
        aria-labelledby={`revoke-${id}`}
        aria-describedby={`means-${id}`}
        onKeyDown={(event) => event.key === "Escape" && leave()}
      >
        <h3 id={`revoke-${id}`}>Revoke {name}?</h3>
        <p id={`means-${id}`}>{means}</p>
        <div class="secondary">
          {facts.map((fact) => (
            <p key={fact}>{fact}</p>
          ))}
        </div>
        <div class="choices">
          <button type="button" class="button primary" onClick={revoke}>
            Revoke {kind}
          </button>
          <button type="button" class="button" ref={keep} onClick={leave}>
            Keep {kind}
          </button>
        </div>
        {silence}
        {problem && <Problem>{problem}</Problem>}
      </div>
    );
  return (
    <div class="item">
      <div>
        <h3>{name}</h3>
        <p class="secondary">{about}</p>
      </div>
      {canRevoke && (
        <button
          type="button"
          class="button"
          ref={button}
          aria-label={`Revoke ${name}`}
          onClick={() => ask(true)}
        >
          Revoke
        </button>
      )}
    </div>
  );
}
