import { type ComponentChildren, createContext } from "preact";
import {
  useCallback,
  useContext,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "preact/hooks";
import { Icon } from "./icon.tsx";
import type { Player } from "./player.ts";
import {
  ask,
  type CorrectedLine,
  type InTurn,
  NoAnswer,
  type Opened,
  type Question,
  Refused,
  type SameWords,
  type Segment,
  type UnplacedCorrection,
} from "./server.ts";
import { Store, useStore } from "./store.ts";
import { counted, momentOf } from "./text.ts";
import { playPressed } from "./transcript.tsx";
import { misheard, type Place, pieces } from "./words.ts";

interface Correcting {
  /** Whether pressing words corrects them instead of playing them. */
  isOn: boolean;
  /** Each of these is done once the page shows it, and throws when the server did not do it. */
  correct: (lines: CorrectedLine[]) => Promise<SameWords>;
  /** Null gives the recording the model's title again. `was` is the owner's title that is on the page. */
  entitle: (title: string | null, was: string | null) => Promise<void>;
  forget: (correction: UnplacedCorrection) => Promise<void>;
  /** What can be done next about the line that was corrected last. */
  next: Store<Next | null>;
  fields: Fields;
  /** Saves every open field, so that leaving loses nothing. False if one couldn't be saved, or still is. */
  finish: () => Promise<boolean>;
}

/** What somebody is typing in now. */
export interface Fields {
  open: Set<{
    /** Saves what was typed, to leave the field. False if that didn't work. */
    save: () => Promise<boolean>;
    /** The line it is over, or null for the title. */
    line: Place | null;
  }>;
  /** While every one of them is being saved, no other opens. It would close unsaved with the last of them. */
  isFinishing: boolean;
  /** After one of them has closed. */
  onClose: () => void;
}

/** How many fields are open. The page they are on stays until none is, or what was typed would go with it. */
export const openFields = new Store(0);

/** Other lines with the same wrong words, before and after they were corrected too. */
interface Next {
  /** The line that was corrected. */
  place: string;
  same: SameWords;
  isDone: boolean;
}

const Context = createContext<Correcting | null>(null);
export const CorrectingProvider = Context.Provider;

function useCorrectingContext(): Correcting {
  const correcting = useContext(Context);
  if (!correcting) throw new Error("words outside of a recording");
  return correcting;
}

export const useIsCorrecting = () => useCorrectingContext().isOn;

/** What can be corrected in one recording. `show` puts the server's answer on the page. */
export function useCorrecting(
  id: string,
  isOn: boolean,
  inTurn: InTurn,
  fields: Fields,
  show: (opened: Opened) => void,
): Correcting {
  const [next] = useState(() => new Store<Next | null>(null));
  useEffect(() => next.set(null), [isOn, next]);
  return useMemo(() => {
    const recording = `/v1/recordings/${encodeURIComponent(id)}`;
    const change = <T extends Opened>(path: string, question: Question): Promise<T> =>
      inTurn(async () => {
        try {
          const answer = await ask<T>(`${recording}/${path}`, question);
          show(answer);
          return answer;
        } catch (error) {
          // Changed on another device, or transcribed again.
          if (error instanceof Refused && [404, 409].includes(error.status))
            show(await ask<Opened>(`${recording}/transcript`));
          throw error;
        }
      });
    return {
      isOn,
      next,
      fields,
      finish: async () => {
        if (fields.isFinishing) return false;
        fields.isFinishing = true;
        try {
          for (const { save } of [...fields.open]) if (!(await save())) return false;
          return true;
        } finally {
          fields.isFinishing = false;
        }
      },
      correct: async (lines) => {
        const question: Question = { method: "PUT", body: { lines } };
        return (await change<Opened & { same_words: SameWords }>("lines", question)).same_words;
      },
      entitle: async (title, was) => {
        await change("title", { method: "PUT", body: { was, title } });
      },
      forget: async (correction) => {
        await change(`corrections/${encodeURIComponent(correction.id)}`, { method: "DELETE" });
      },
    };
  }, [id, isOn, inTurn, show, next, fields]);
}

const CHANGED = "Nothing was saved, because this has changed on your server. Look again.";

function problemOf(error: unknown): string {
  if (error instanceof NoAnswer) return "Your server didn't answer. Try again.";
  if (error instanceof Refused && [404, 409].includes(error.status)) return CHANGED;
  return "Your server ran into a problem. Its log has the details.";
}

/** Sends one thing at a time, and says why the last one wasn't done. `send` answers whether this one was. */
function useSending() {
  const [isBusy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const isSending = useRef(false);
  const send = useCallback(async (doing: () => Promise<void>): Promise<boolean> => {
    if (isSending.current) return false;
    isSending.current = true;
    setBusy(true);
    setProblem(null);
    try {
      await doing();
      return true;
    } catch (error) {
      setProblem(problemOf(error));
      return false;
    } finally {
      isSending.current = false;
      setBusy(false);
    }
  }, []);
  return { isBusy, problem, send, forgive: () => setProblem(null) };
}

type Selected = [start: number, end: number] | null;

/** On one line, as the server takes it. */
const tidy = (typed: string) => typed.replace(/\s+/g, " ").trim();

function Field({
  line,
  label,
  verb,
  now,
  selected,
  maxLength,
  isBusy,
  problem,
  onSave,
  onCancel,
}: {
  /** The line it is over, or null for the title. */
  line: Place | null;
  label: string;
  verb: string;
  now: string;
  /** The word that was pressed, to type over. */
  selected: Selected;
  maxLength: number;
  isBusy: boolean;
  problem: string | null;
  /** False if it stays open. `isLeaving` is for a press on Done, and not on this field's own button. */
  onSave: (text: string, isLeaving: boolean) => Promise<boolean>;
  onCancel: () => void;
}) {
  const { fields } = useCorrectingContext();
  const field = useRef<HTMLTextAreaElement>(null);
  const id = useId();
  // As tall as its words, like the line it stands in for.
  const fit = () => {
    const element = field.current;
    if (!element) return;
    element.style.height = "auto";
    element.style.height = `${element.scrollHeight + element.offsetHeight - element.clientHeight}px`;
  };
  // Before the page is drawn, so that what is typed right after the press isn't lost.
  useLayoutEffect(() => {
    fit();
    field.current?.focus();
    field.current?.setSelectionRange(...(selected ?? [now.length, now.length]));
    // With its buttons, which can be below the edge of the screen.
    field.current?.form?.scrollIntoView({ block: "nearest" });
    addEventListener("resize", fit);
    return () => removeEventListener("resize", fit);
  }, []);
  const save = async (isLeaving = false) => {
    const text = tidy(field.current?.value ?? "");
    if (text) return onSave(text, isLeaving);
    field.current?.focus();
    return false;
  };
  // Before the next answer can come, which has to know what is open.
  useLayoutEffect(() => {
    const open = { save: () => save(true), line };
    fields.open.add(open);
    return () => fields.open.delete(open);
  });
  useLayoutEffect(() => {
    openFields.set(openFields.value + 1);
    return () => {
      openFields.set(openFields.value - 1);
      fields.onClose();
    };
  }, [fields]);
  return (
    <form
      class="correction"
      lang="en"
      onSubmit={(event) => {
        event.preventDefault();
        save();
      }}
      onKeyDown={(event) => {
        // Enter also picks a word that a Japanese or Chinese keyboard offers.
        if (event.isComposing) return;
        if (event.key === "Escape") onCancel();
        if (event.key !== "Enter" || event.target !== field.current) return;
        event.preventDefault();
        save();
      }}
    >
      <textarea
        ref={field}
        rows={1}
        defaultValue={now}
        maxLength={maxLength}
        // What is typed while the server saves would go with the field when it closes.
        readOnly={isBusy}
        autocomplete="off"
        enterkeyhint="done"
        aria-label={label}
        aria-describedby={problem ? `${id}-problem` : undefined}
        onInput={fit}
      />
      {problem && (
        <p id={`${id}-problem`} role="alert">
          {problem}
        </p>
      )}
      <div class="choices">
        <button type="submit" class="button primary" aria-disabled={isBusy}>
          {verb}
        </button>
        <button type="button" class="button" aria-disabled={isBusy} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

/** Something that was said or done, and the one button that goes with it. */
function Note({
  children,
  verb,
  about,
  isBusy,
  onPress,
}: {
  children: ComponentChildren;
  verb: string;
  /** What the button is about, for somebody who doesn't see what is beside it. */
  about?: string;
  isBusy: boolean;
  onPress: () => void;
}) {
  return (
    <div class="note secondary" lang="en">
      <p>{children}</p>
      <button type="button" class="link" aria-disabled={isBusy} aria-label={about} onClick={onPress}>
        {verb}
      </button>
    </div>
  );
}

/** Words that open a field when they are pressed. */
function Editable({
  line = null,
  text,
  version = text,
  words,
  selectedIn,
  label,
  verb,
  maxLength,
  isTitle = false,
  onSave,
  before,
  children,
}: {
  /** Which line it is, unless it is the title. */
  line?: Place | null;
  text: string;
  /** What another device can have changed, which nobody may write over unseen. */
  version?: string | null;
  words: ComponentChildren;
  /** The word that was pressed, as a place in the text. */
  selectedIn: (event: MouseEvent) => Selected;
  label: string;
  verb: string;
  maxLength: number;
  isTitle?: boolean;
  /** Null takes the correction back. */
  onSave: (text: string | null) => Promise<void>;
  /** What was there before it was corrected. */
  before: ComponentChildren;
  children?: ComponentChildren;
}) {
  const { fields } = useCorrectingContext();
  const [isOpen, setOpen] = useState(false);
  const { isBusy, problem, send, forgive } = useSending();
  // While somebody types, the page can get a newer version than the one they opened. The field is over it, so
  // it says what is there now, before a save takes its place.
  const [opened, setOpened] = useState({ text, version });
  const [isTold, setTold] = useState(false);
  const isNewer = version !== opened.version;
  const [selected, setSelected] = useState<Selected>(null);
  const button = useRef<HTMLButtonElement>(null);
  const wasOpen = useRef(false);
  const close = () => {
    forgive();
    setOpen(false);
  };
  useEffect(() => {
    // The field had the focus and is gone. If the focus is elsewhere by now, it stays there.
    if (wasOpen.current && !isOpen && document.activeElement === document.body) button.current?.focus();
    wasOpen.current = isOpen;
  }, [isOpen]);
  if (isOpen)
    return (
      <Field
        line={line}
        label={label}
        verb={verb}
        now={opened.text}
        selected={selected}
        maxLength={maxLength}
        isBusy={isBusy}
        problem={
          isNewer && isTold
            ? `This has changed on your server. It now says "${text}". Save to replace that, or cancel to keep it.`
            : problem === CHANGED
              ? "Your server can't find this any more, so nothing was saved. Copy your words before you cancel."
              : problem
        }
        onCancel={() => !isBusy && close()}
        onSave={async (typed, isLeaving) => {
          // Once somebody is told what is there now, saving the words from before replaces that too.
          const isUntouched = typed === opened.text && !(isNewer && isTold);
          if (!isUntouched && isNewer && typed !== text && (isLeaving || !isTold)) {
            setTold(true);
            return false;
          }
          const isSaved = isUntouched || (await send(() => onSave(typed)));
          if (isSaved) close();
          // Refused for a version that this page didn't have yet, and has now.
          else setTold(true);
          return isSaved;
        }}
      />
    );
  const press = (
    <button
      ref={button}
      type="button"
      class="editable"
      onClick={(event) => {
        if (fields.isFinishing) return;
        setSelected(selectedIn(event));
        forgive();
        setOpened({ text, version });
        setTold(false);
        setOpen(true);
      }}
    >
      <span class="spoken-only" lang="en">
        Correct{" "}
      </span>
      {words}
    </button>
  );
  return (
    <>
      {isTitle ? <h2>{press}</h2> : press}
      {before && (
        <Note
          verb="Undo"
          about={isTitle ? "Undo the title" : `Undo "${text}"`}
          isBusy={isBusy}
          onPress={() => send(() => onSave(null))}
        >
          {before}
        </Note>
      )}
      {problem && (
        <p role="alert" lang="en">
          {problem}
        </p>
      )}
      {children}
    </>
  );
}

/** One line of the transcript while its words can be corrected. `words` are its words as they are drawn. */
export function CorrectableLine({ place, words }: { place: Place; words: ComponentChildren }) {
  const { correct, next } = useCorrectingContext();
  const { key, number, count, segment } = place;
  const { start_ms, text, heard } = segment;
  return (
    <Editable
      line={place}
      text={text}
      words={words}
      selectedIn={(event) => placeOf(event, segment)}
      label="What was said"
      verb="Save words"
      maxLength={10_000}
      onSave={async (typed) => {
        const line = { start_ms, number, count, was: text, text: typed ?? heard ?? text };
        const same = await correct([line]);
        next.set(typed !== null && same.lines.length > 0 ? { place: key, same, isDone: false } : null);
      }}
      before={heard !== null && `Your server heard "${misheard(heard, text)}"`}
    >
      <SameWordsNext place={key} />
    </Editable>
  );
}

function SameWordsNext({ place }: { place: string }) {
  const { correct, next } = useCorrectingContext();
  const now = useStore(next);
  const { isBusy, problem, send } = useSending();
  if (now?.place !== place) return null;
  const { words, lines } = now.same;
  const [word] = words;
  const more = counted(lines.length, "more line");
  const act = () =>
    send(async () => {
      if (now.isDone) {
        await correct(lines.map((line) => ({ ...line, was: line.text, text: line.was })));
        next.set({ ...now, isDone: false });
      } else {
        await correct(lines);
        next.set({ ...now, isDone: true });
      }
    });
  return (
    <div role="status">
      <Note
        verb={now.isDone ? "Undo" : `Correct ${counted(lines.length, "line")}`}
        about={now.isDone ? `Undo in ${more}` : undefined}
        isBusy={isBusy}
        onPress={act}
      >
        {now.isDone
          ? `Corrected ${more}`
          : words.length === 1 && word
            ? `"${word.heard}" is in ${more}`
            : `The same words are in ${more}`}
      </Note>
      {problem && <p role="alert">{problem}</p>}
    </div>
  );
}

/** Which word was pressed, as a place in the line's text and without the signs around it. */
function placeOf(event: MouseEvent, segment: Segment): Selected {
  const pressed = event.target instanceof Element ? event.target.closest<HTMLElement>("[data-word]") : null;
  if (!pressed) return null;
  const index = Number(pressed.dataset.word);
  let start = 0;
  for (const { text, word } of pieces(segment)) {
    if (word === index) {
      const [, before = "", said = ""] = text.match(/^([\p{P}\p{S}]*)(.*?)[\p{P}\p{S}]*$/su) ?? [];
      return [start + before.length, start + before.length + said.length];
    }
    start += text.length;
  }
  return null;
}

/** The recording's title, which can be corrected like a line. */
export function Title({ title, written }: { title: string; written: string | null }) {
  const { isOn, entitle } = useCorrectingContext();
  if (!isOn) return <h2>{title}</h2>;
  const own = written === null ? null : title;
  return (
    <div>
      <Editable
        isTitle
        text={title}
        // The model's title can become another at any time, and gives way to the owner's.
        version={own}
        words={title}
        selectedIn={() => [0, title.length]}
        label="Title"
        verb="Save title"
        maxLength={200}
        onSave={(typed) => entitle(typed, own)}
        before={written !== null && `Your server wrote "${written}"`}
      />
    </div>
  );
}

/** Corrections of an earlier transcript that this one has no place for. Nothing is dropped unsaid. */
export function Unplaced({
  corrections,
  lengthMs,
  player,
}: {
  corrections: UnplacedCorrection[];
  lengthMs: number;
  player: Player;
}) {
  const [isOpen, setOpen] = useState(false);
  const id = useId();
  const { forget } = useCorrectingContext();
  const { isBusy, problem, send } = useSending();
  if (!corrections.length) return null;
  const count = corrections.length;
  return (
    <section class="unplaced">
      <button
        type="button"
        class="unfold"
        aria-expanded={isOpen}
        aria-controls={isOpen ? id : undefined}
        onClick={() => setOpen(!isOpen)}
      >
        {counted(count, "correction")} {count === 1 ? "no longer fits" : "no longer fit"}
        <Icon name="down" />
      </button>
      {isOpen && (
        <div id={id}>
          <p class="secondary">
            Your server made this transcript again and hears other words here now. Correct those, or remove
            what you corrected before.
          </p>
          {/* biome-ignore lint/a11y/useKeyWithClickEvents: with a keyboard, the time beside each one does this. */}
          <ul class="items" onClick={(event) => playPressed(event, player)}>
            {corrections.map((correction) => {
              const { id, kind, start_ms, heard, corrected } = correction;
              const at = momentOf(correction, lengthMs);
              return (
                <li key={id}>
                  <button type="button" data-from={start_ms} aria-label={`Play from ${at}`}>
                    {at}
                  </button>
                  <div class="note">
                    <p>
                      {kind === "title" ? "The title " : ""}"{heard}" was corrected to "{corrected}"
                    </p>
                    <button
                      type="button"
                      class="link"
                      aria-disabled={isBusy}
                      aria-label={`Remove "${corrected}"`}
                      onClick={() => send(() => forget(correction))}
                    >
                      Remove
                    </button>
                  </div>
                </li>
              );
            })}
          </ul>
          {problem && <p role="alert">{problem}</p>}
        </div>
      )}
    </section>
  );
}
