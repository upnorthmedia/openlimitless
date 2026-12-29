import { type ComponentChildren, createContext } from "preact";
import { useCallback, useContext, useEffect, useId, useMemo, useRef, useState } from "preact/hooks";
import { Icon } from "./icon.tsx";
import {
  type Answer,
  ask,
  type InTurn,
  NoAnswer,
  type People,
  type Person,
  type Question,
  Refused,
  type Speaker,
  type Transcript,
  useAnswer,
} from "./server.ts";
import { Store, useStore } from "./store.ts";
import { momentOf } from "./text.ts";
import type { Place } from "./words.ts";

interface Naming {
  people: Answer<People>;
  /** Which of them is the owner. */
  selfId: string | null;
  /** Whether the server has a language model to answer questions with. */
  canAsk: boolean;
  /** Each of these is done once the page shows it, and throws when the server did not do it. */
  call: (speaker: Speaker, name: string) => Promise<void>;
  /** Says it of these lines only. Null takes the name off and gives no other. */
  callLines: (lines: Place[], name: string | null) => Promise<void>;
  rename: (person: Person, name: string) => Promise<void>;
  remove: (person: Person) => Promise<void>;
  /** Null takes it back. */
  markSelf: (person: Person | null) => Promise<void>;
}

const NamingContext = createContext<Naming | null>(null);
const OpenForm = createContext<Store<string | null> | null>(null);

export function NamingProvider({ value, children }: { value: Naming; children: ComponentChildren }) {
  const [open] = useState(() => new Store<string | null>(null));
  return (
    <OpenForm.Provider value={open}>
      <NamingContext.Provider value={value}>{children}</NamingContext.Provider>
    </OpenForm.Provider>
  );
}

/** What can be said about the speakers of one recording. `show` puts a transcript on the page. */
export function useNaming(
  id: string,
  { hasSpeakers, canAsk }: { hasSpeakers: boolean; canAsk: boolean },
  inTurn: InTurn,
  show: (transcript: Transcript) => void,
): Naming {
  // Asked for with the transcript, so that a form opens with the names in it and doesn't grow under a finger.
  const [people, askAgain] = useAnswer<People>(hasSpeakers ? "/v1/people" : null);
  // What was pressed last, over what the list says: one that was asked for before can still come in after.
  const [marked, setMarked] = useState<string | null>();
  const recording = `/v1/recordings/${encodeURIComponent(id)}`;
  return useMemo(() => {
    const look = async () => {
      askAgain();
      show((await ask<{ transcript: Transcript }>(`${recording}/transcript`)).transcript);
    };
    const change = (path: string, question: Question) =>
      inTurn(async () => {
        try {
          await ask(path, question);
        } catch (error) {
          // Somebody removed them on another device, or the recording was labeled again.
          if (error instanceof Refused && hasChanged(error)) await look();
          throw error;
        }
        await look();
      });
    const personAt = ({ id }: Person) => `/v1/people/${encodeURIComponent(id)}`;
    return {
      people,
      selfId: marked === undefined && people.state === "ready" ? people.value.self_id : (marked ?? null),
      canAsk,
      call: ({ number }, name) =>
        change(`${recording}/speakers/${number}`, { method: "PUT", body: { name } }),
      callLines: (places, name) => {
        const lines = places.map(({ number, count, segment: { start_ms, text } }) => ({
          start_ms,
          number,
          count,
          text,
        }));
        return change(`${recording}/lines/speaker`, { method: "PUT", body: { lines, name } });
      },
      rename: (person, name) => change(personAt(person), { method: "PATCH", body: { name } }),
      remove: (person) => change(personAt(person), { method: "DELETE" }),
      markSelf: async (person) => {
        const person_id = person?.id ?? null;
        setMarked(person_id);
        try {
          await ask("/v1/people/self", { method: "PUT", body: { person_id } });
        } catch (error) {
          setMarked(undefined);
          throw error;
        } finally {
          askAgain();
        }
      },
    };
  }, [people, marked, canAsk, askAgain, recording, inTurn, show]);
}

/** On one line, as the server takes it. */
const tidy = (typed: string) => typed.replace(/\s+/g, " ").trim();

const hasChanged = ({ status, code }: Refused) => status === 404 || code === "transcript_changed";

/** Said when every line was unchecked. */
class NoLines extends Error {}

function problemOf(error: unknown, name: string): string {
  if (error instanceof NoLines) return "Check at least one line first.";
  if (error instanceof NoAnswer) return "Your server didn't answer. Try again.";
  if (error instanceof Refused && error.code === "name_taken")
    return `Someone else is already called ${name}. If they spoke here, choose "Someone else spoke here" instead.`;
  if (error instanceof Refused && hasChanged(error))
    return "Nothing was saved, because this speaker has changed on your server. Look again.";
  return "Your server ran into a problem. Its log has the details.";
}

/**
 * Above the first line of each turn. Pressing the name unfolds what can be said about who it is. `turn` is the
 * lines until somebody else speaks.
 */
export function SpeakerName({
  speaker,
  turn,
  lengthMs,
}: {
  speaker: Speaker | null;
  turn: Place[];
  lengthMs: number;
}) {
  const open = useContext(OpenForm);
  if (!open) throw new Error("a speaker outside of a recording");
  const id = useId();
  const isThisForm = useCallback((active: string | null) => active === id, [id]);
  const isOpen = useStore(open, isThisForm);
  const [isBusy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const panel = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const person = speaker?.person;
  const send: Send = async (doing, { name = "", stays = false } = {}) => {
    const startedIn = panel.current;
    if (isBusy || !startedIn) return;
    const line = startedIn.closest("li");
    const stillHere = () => open.value === id && (panel.current === startedIn || !button.current);
    setBusy(true);
    setProblem(null);
    try {
      await doing();
      // A save can finish after its form closed, even after that same speaker was opened again.
      if (stays || !stillHere()) return;
      // Safari gives a pressed button no focus. The name is gone where the one before goes on, and the time
      // stays.
      const { activeElement, body } = document;
      if (activeElement === body || startedIn.contains(activeElement))
        (button.current ?? line?.querySelector("button"))?.focus();
      open.set(null);
    } catch (error) {
      if (stillHere()) setProblem(problemOf(error, name));
    } finally {
      setBusy(false);
    }
  };
  const step = { isBusy, problem, send, forget: () => setProblem(null) };
  const here = { turn, lengthMs };
  return (
    <div class="speaker">
      <button
        ref={button}
        type="button"
        class={speaker ? "unfold" : "unfold unknown"}
        aria-expanded={isOpen}
        aria-controls={isOpen ? id : undefined}
        onClick={() => {
          open.set(open.value === id ? null : id);
          setProblem(null);
        }}
      >
        {speaker ? calledNow(speaker) : "Unknown speaker"}
        <Icon name="down" />
      </button>
      {isOpen && (
        <div id={id} class="naming" ref={panel}>
          {!speaker ? (
            <WhoSaidThis {...here} {...step} />
          ) : person ? (
            <Named key={person.id} speaker={speaker} person={person} {...here} {...step} />
          ) : (
            <Unnamed key={speaker.number} speaker={speaker} {...here} {...step} />
          )}
        </div>
      )}
    </div>
  );
}

const calledNow = ({ number, person }: Speaker) => person?.name ?? `Speaker ${number}`;

/** The lines that a name stands above. */
interface Here {
  turn: Place[];
  lengthMs: number;
}

type Send = (doing: () => Promise<void>, about?: { name?: string; stays?: boolean }) => Promise<void>;

interface Step {
  isBusy: boolean;
  /** Why the last thing that was sent wasn't done. Each part shows it beside what can be sent again. */
  problem: string | null;
  send: Send;
  /** Takes away what went wrong in the step before. */
  forget: () => void;
}

function useNamingContext(): Naming {
  const naming = useContext(NamingContext);
  if (!naming) throw new Error("a speaker outside of a recording");
  return naming;
}

/** So many of the people who have a name are in the open. */
const FEW = 8;

function WhoIsThis({
  not,
  isBusy,
  problem,
  send,
  say,
  sayNobody,
  children,
}: Step & {
  /** Who it is said not to be. */
  not?: Person | null;
  say: (name: string) => Promise<void>;
  /** For when nobody knows who it is, if that can be said. */
  sayNobody?: () => Promise<void>;
  children?: string;
}) {
  const { people } = useNamingContext();
  const [typed, setTyped] = useState("");
  const [isLong, setLong] = useState(false);
  const looked = tidy(typed).toLocaleLowerCase();
  const known =
    people.state === "ready"
      ? people.value.people.filter(
          ({ id, name }) => id !== not?.id && name.toLocaleLowerCase().includes(looked),
        )
      : [];
  const choose = (name: string) => send(() => say(name), { name });
  return (
    <>
      <NameField
        label="Who is this?"
        verb="Save name"
        isBusy={isBusy}
        problem={problem}
        onType={setTyped}
        onName={choose}
      />
      {known.length > 0 && (
        // biome-ignore lint/a11y/useSemanticElements: a fieldset is for the parts of a form, and each of these is sent by itself.
        <div class="choices" role="group" aria-label="People you named">
          {known.slice(0, isLong ? undefined : FEW).map(({ id, name }) => (
            <button key={id} type="button" class="button" aria-disabled={isBusy} onClick={() => choose(name)}>
              {name}
            </button>
          ))}
          {known.length > FEW && !isLong && (
            <button type="button" class="link" onClick={() => setLong(true)}>
              Show all {known.length} people
            </button>
          )}
        </div>
      )}
      {sayNobody && (
        <button type="button" class="button" aria-disabled={isBusy} onClick={() => send(sayNobody)}>
          Leave without a name
        </button>
      )}
      {children && <p class="secondary">{children}</p>}
    </>
  );
}

function Unnamed({ speaker, turn, lengthMs, ...step }: Step & Here & { speaker: Speaker }) {
  const { call } = useNamingContext();
  const [isElse, setElse] = useState(false);
  const turnTo = (next: boolean) => {
    step.forget();
    setElse(next);
  };
  if (isElse)
    return (
      <>
        <WhoSaidThis speaker={speaker} turn={turn} lengthMs={lengthMs} {...step} />
        <button type="button" class="button" onClick={() => turnTo(false)}>
          Keep {calledNow(speaker)}
        </button>
      </>
    );
  return (
    <>
      <WhoIsThis {...step} say={(name) => call(speaker, name)}>
        Your server also uses the name in other recordings where it hears this voice.
      </WhoIsThis>
      <button type="button" class="button" onClick={() => turnTo(true)}>
        Someone else spoke here
      </button>
    </>
  );
}

/** Asks who said the lines of one turn, or some of them. For someone with a name, it can be all of theirs. */
function WhoSaidThis({ speaker, turn, lengthMs, ...step }: Step & Here & { speaker?: Speaker }) {
  const { call, callLines } = useNamingContext();
  const [isAll, setAll] = useState(false);
  // Those left out, so that lines which come while this is open are in.
  const [without, setWithout] = useState<ReadonlySet<string>>(new Set());
  const id = useId();
  const person = speaker?.person;
  const chosen = turn.filter(({ key }) => !without.has(key));
  const sayOf = async (name: string | null) => {
    if (chosen.length === 0) throw new NoLines();
    await callLines(chosen, name);
  };
  const isOne = turn.length === 1;
  const which = !isAll && !isOne && (
    // biome-ignore lint/a11y/useSemanticElements: a legend would say again what the choice above it says.
    <div class="which" role="group" aria-label="Lines">
      {turn.map(({ key, segment }) => (
        <label key={key} class="check">
          <input
            type="checkbox"
            checked={!without.has(key)}
            onChange={({ currentTarget }) => {
              const now = new Set(without);
              if (currentTarget.checked) now.delete(key);
              else now.add(key);
              setWithout(now);
            }}
          />
          <span>
            <span class="secondary">{momentOf(segment, lengthMs)}</span> {segment.text}
          </span>
        </label>
      ))}
    </div>
  );
  return (
    <>
      {person ? (
        <fieldset>
          <legend>What did someone else say?</legend>
          <label class="check">
            <input type="radio" name={id} checked={!isAll} onChange={() => setAll(false)} />
            {isOne ? "Only this line" : "Only these lines"}
          </label>
          {which}
          <label class="check">
            <input type="radio" name={id} checked={isAll} onChange={() => setAll(true)} />
            Everything {person.name} says in this recording
          </label>
        </fieldset>
      ) : (
        which
      )}
      <WhoIsThis
        {...step}
        not={person}
        say={(name) => (isAll && speaker ? call(speaker, name) : sayOf(name))}
        sayNobody={speaker && !isAll ? () => sayOf(null) : undefined}
      />
    </>
  );
}

function NameField({
  label,
  verb,
  isBusy,
  problem,
  now = "",
  onType,
  onName,
}: {
  label: string;
  verb: string;
  isBusy: boolean;
  problem: string | null;
  /** The name to change, if there is one. */
  now?: string;
  onType?: (typed: string) => void;
  onName: (name: string) => void;
}) {
  const field = useRef<HTMLInputElement>(null);
  const id = useId();
  useEffect(() => {
    field.current?.focus();
    field.current?.select();
  }, []);
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        const name = tidy(field.current?.value ?? "");
        if (name) onName(name);
        else field.current?.focus();
      }}
    >
      <label for={id}>{label}</label>
      <div class="choices">
        <input
          id={id}
          ref={field}
          defaultValue={now}
          maxLength={100}
          autocomplete="off"
          autocapitalize="words"
          spellcheck={false}
          aria-describedby={problem ? `${id}-problem` : undefined}
          onInput={(event) => onType?.(event.currentTarget.value)}
        />
        <button type="submit" class="button primary" aria-disabled={isBusy}>
          {verb}
        </button>
      </div>
      {problem && (
        <p id={`${id}-problem`} role="alert">
          {problem}
        </p>
      )}
    </form>
  );
}

function Named({
  speaker,
  person,
  turn,
  lengthMs,
  ...step
}: Step & Here & { speaker: Speaker; person: Person }) {
  const { rename, remove } = useNamingContext();
  const { isBusy, problem, send, forget } = step;
  const [doing, setDoing] = useState<"rename" | "correct" | "remove" | null>(null);
  const first = useRef<HTMLButtonElement>(null);
  const keep = useRef<HTMLButtonElement>(null);
  const { name } = person;
  const go = (next: typeof doing) => {
    forget();
    setDoing(next);
  };
  const wasDoing = useRef(doing);
  // The button that was pressed is gone. A name field takes the focus by itself.
  useEffect(() => {
    if (doing === "remove") keep.current?.focus();
    if (!doing && wasDoing.current) first.current?.focus();
    wasDoing.current = doing;
  }, [doing]);

  if (!doing)
    return (
      <>
        <ThisIsMe person={person} isBusy={isBusy} send={send} />
        {problem && <p role="alert">{problem}</p>}
        <div class="choices">
          <button ref={first} type="button" class="button" onClick={() => go("rename")}>
            Change name
          </button>
          <button type="button" class="button" onClick={() => go("correct")}>
            Someone else spoke here
          </button>
          <button type="button" class="button" onClick={() => go("remove")}>
            Remove {name}
          </button>
        </div>
      </>
    );
  const back = (
    <button ref={keep} type="button" class="button" onClick={() => go(null)}>
      Keep {name}
    </button>
  );
  if (doing === "remove")
    return (
      <>
        <h3>Remove {name}?</h3>
        <p>
          Your server forgets this name and voice in every recording. What {name} said stays, under a number
          such as Speaker&nbsp;1.
        </p>
        {problem && <p role="alert">{problem}</p>}
        <div class="choices">
          {back}
          <button
            type="button"
            class="button primary"
            aria-disabled={isBusy}
            onClick={() => send(() => remove(person))}
          >
            Remove {name}
          </button>
        </div>
      </>
    );
  return (
    <>
      {doing === "rename" ? (
        <>
          <NameField
            label={`New name for ${name}`}
            verb="Change name"
            isBusy={isBusy}
            problem={problem}
            now={name}
            onName={(name) => send(() => rename(person, name), { name })}
          />
          <p class="secondary">It changes in every recording.</p>
        </>
      ) : (
        <WhoSaidThis speaker={speaker} turn={turn} lengthMs={lengthMs} {...step} />
      )}
      {back}
    </>
  );
}

function ThisIsMe({ person, isBusy, send }: Pick<Step, "isBusy" | "send"> & { person: Person }) {
  const { people, selfId, canAsk, markSelf } = useNamingContext();
  const id = useId();
  if (people.state !== "ready") return null;
  const isMe = selfId === person.id;
  const other = people.value.people.find(({ id }) => id === selfId && id !== person.id);
  return (
    <div>
      <label class="check">
        <input
          type="checkbox"
          checked={isMe}
          aria-disabled={isBusy}
          aria-describedby={canAsk ? id : undefined}
          onChange={() => send(() => markSelf(isMe ? null : person), { stays: true })}
        />
        This is me
      </label>
      {canAsk && (
        <p id={id} class="secondary">
          Used for questions about what you said.
        </p>
      )}
      {other && <p class="secondary">You're marked as {other.name} now.</p>}
    </div>
  );
}
