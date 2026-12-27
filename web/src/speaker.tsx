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

interface Naming {
  people: Answer<People>;
  /** Which of them is the owner. */
  selfId: string | null;
  /** Whether the server has a language model to answer questions with. */
  canAsk: boolean;
  /** Each of these is done once the page shows it, and throws when the server did not do it. */
  call: (speaker: Speaker, name: string) => Promise<void>;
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
          if (error instanceof Refused && error.status === 404) await look();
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

function problemOf(error: unknown, name: string): string {
  if (error instanceof NoAnswer) return "Your server didn't answer. Try again.";
  if (error instanceof Refused && error.code === "name_taken")
    return `Someone else is already called ${name}. If they spoke here, choose "Someone else spoke here" instead.`;
  if (error instanceof Refused && error.status === 404)
    return "Nothing was saved, because this speaker has changed on your server. Look again.";
  return "Your server ran into a problem. Its log has the details.";
}

/** Above the first line of each turn. Pressing the name unfolds what can be said about who it is. */
export function SpeakerName({ speaker }: { speaker: Speaker | null }) {
  if (!speaker) return <span class="speaker secondary">Unknown speaker</span>;
  return <KnownSpeaker speaker={speaker} />;
}

function KnownSpeaker({ speaker }: { speaker: Speaker }) {
  const open = useContext(OpenForm);
  if (!open) throw new Error("a speaker outside of a recording");
  const id = useId();
  const isThisForm = useCallback((active: string | null) => active === id, [id]);
  const isOpen = useStore(open, isThisForm);
  const [isBusy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const panel = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const { number, person } = speaker;
  const send: Send = async (doing, { name = "", stays = false } = {}) => {
    const startedIn = panel.current;
    if (isBusy || !startedIn) return;
    const stillHere = () => open.value === id && panel.current === startedIn;
    setBusy(true);
    setProblem(null);
    try {
      await doing();
      // A save can finish after its form closed, even after that same speaker was opened again.
      if (stays || !stillHere()) return;
      // Safari gives a pressed button no focus.
      const { activeElement, body } = document;
      if (activeElement === body || startedIn.contains(activeElement)) button.current?.focus();
      open.set(null);
    } catch (error) {
      if (stillHere()) setProblem(problemOf(error, name));
    } finally {
      setBusy(false);
    }
  };
  const step = { speaker, isBusy, problem, send, forget: () => setProblem(null) };
  return (
    <div class="speaker">
      <button
        ref={button}
        type="button"
        class="unfold"
        aria-expanded={isOpen}
        aria-controls={isOpen ? id : undefined}
        onClick={() => {
          open.set(open.value === id ? null : id);
          setProblem(null);
        }}
      >
        {person?.name ?? `Speaker ${number}`}
        <Icon name="down" />
      </button>
      {isOpen && (
        <div id={id} class="naming" ref={panel}>
          {person ? (
            <Named key={person.id} person={person} {...step} />
          ) : (
            <WhoIsThis {...step}>
              Your server also uses the name in other recordings where it hears this voice.
            </WhoIsThis>
          )}
        </div>
      )}
    </div>
  );
}

type Send = (doing: () => Promise<void>, about?: { name?: string; stays?: boolean }) => Promise<void>;

interface Step {
  speaker: Speaker;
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

function WhoIsThis({ speaker, isBusy, problem, send, children }: Step & { children: string }) {
  const { people, call } = useNamingContext();
  const [typed, setTyped] = useState("");
  const [isLong, setLong] = useState(false);
  const looked = tidy(typed).toLocaleLowerCase();
  const known =
    people.state === "ready"
      ? people.value.people.filter(
          ({ id, name }) => id !== speaker.person?.id && name.toLocaleLowerCase().includes(looked),
        )
      : [];
  const say = (name: string) => send(() => call(speaker, name), { name });
  return (
    <>
      <NameField
        label="Who is this?"
        verb="Save name"
        isBusy={isBusy}
        problem={problem}
        onType={setTyped}
        onName={say}
      />
      {known.length > 0 && (
        // biome-ignore lint/a11y/useSemanticElements: a fieldset is for the parts of a form, and each of these is sent by itself.
        <div class="choices" role="group" aria-label="People you named">
          {known.slice(0, isLong ? undefined : FEW).map(({ id, name }) => (
            <button key={id} type="button" class="button" aria-disabled={isBusy} onClick={() => say(name)}>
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
      <p class="secondary">{children}</p>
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

function Named({ person, ...step }: Step & { person: Person }) {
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
        <WhoIsThis {...step}>It changes in this recording only.</WhoIsThis>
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
