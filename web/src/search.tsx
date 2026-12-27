import { useEffect, useRef } from "preact/hooks";
import { AskRow } from "./answer.tsx";
import { Icon } from "./icon.tsx";
import { Link } from "./link.tsx";
import { Message, ServerProblem, Waiting } from "./message.tsx";
import { searchFor } from "./place.ts";
import { type Result, useAnswer } from "./server.ts";
import { counted, fullNameOf, momentOf, recordings } from "./text.ts";
import { snippetPieces } from "./words.ts";

/** The most that the server gives. */
const MOST = 100;

interface Found {
  query: string;
  /** Whether the server has a language model to answer questions with. */
  can_ask: boolean;
  untranscribed: number;
  results: Result[];
  /** Recordings that lack one of the words, when there are no results. Not from a server older than that. */
  partial_results?: PartialResult[];
}

interface PartialResult extends Result {
  missing_word: string;
}

/** What there is to list: either all of it fits, or all of it lacks one word. */
export function listed(found: Found): (Result & Partial<PartialResult>)[] {
  return found.results.length ? found.results : (found.partial_results ?? []);
}

export function useSearch(query: string) {
  return useAnswer<Found>(query ? `/v1/search?q=${encodeURIComponent(query)}&limit=${MOST}` : null);
}

export function SearchField({ query }: { query: string }) {
  const field = useRef<HTMLInputElement>(null);
  const applied = useRef(query);
  const timer = useRef(0);

  // The address can change without typing, by going back. What is being typed stays.
  useEffect(() => {
    if (field.current && query !== applied.current) field.current.value = applied.current = query;
  }, [query]);
  useEffect(() => () => window.clearTimeout(timer.current), []);

  function apply(): void {
    window.clearTimeout(timer.current);
    const typed = field.current?.value.trim() ?? "";
    if (typed === applied.current) return;
    applied.current = typed;
    searchFor(typed);
  }

  function clear(): void {
    if (!field.current) return;
    field.current.value = "";
    field.current.focus();
    apply();
  }

  return (
    <search>
      <form
        class="search"
        onSubmit={(event) => {
          event.preventDefault();
          apply();
        }}
      >
        <div class="label">
          <label for="search">Search recordings</label>
          {query && (
            <button type="button" class="link" onClick={clear}>
              Clear search
            </button>
          )}
        </div>
        <div class="field">
          <Icon name="search" />
          <input
            id="search"
            ref={field}
            type="search"
            defaultValue={query}
            maxLength={500}
            autocomplete="off"
            enterkeyhint="search"
            onInput={() => {
              window.clearTimeout(timer.current);
              timer.current = window.setTimeout(apply, 300);
            }}
          />
        </div>
      </form>
    </search>
  );
}

function NoResults({ query, untranscribed }: Found) {
  return (
    <Message icon="search" title={`No results for "${query}"`}>
      <p>
        {untranscribed === 0 && "Try other words for what was said."}
        {untranscribed === 1 &&
          "1 recording doesn't have a transcript yet, so search can't find words in it."}
        {untranscribed > 1 &&
          `${recordings(untranscribed)} don't have a transcript yet, so search can't find words in them.`}
      </p>
    </Message>
  );
}

export function Results({
  search: [answer, askAgain],
  query,
  current,
  question,
}: {
  search: ReturnType<typeof useSearch>;
  query: string;
  current: string | null;
  /** The question whose answer is open, or led to the recording that is. */
  question: string | null;
}) {
  if (answer.state === "refused") return <ServerProblem title="Can't search" askAgain={askAgain} />;
  if (answer.state === "asking") return <Waiting>Searching</Waiting>;
  const { value } = answer;
  const results = listed(value);
  const isPartial = !value.results.length;
  return (
    <>
      {value.can_ask && <AskRow query={query} question={question} isOpen={!current} />}
      <div role="status">
        {value.query !== query ? (
          <p class="secondary">Searching</p>
        ) : results.length ? (
          <p class="secondary">
            {results.length === MOST
              ? `The ${MOST} best ${isPartial ? "partial " : ""}matches`
              : isPartial
                ? counted(results.length, "partial match", "partial matches")
                : recordings(results.length)}
          </p>
        ) : (
          <NoResults {...value} />
        )}
      </div>
      {results.length > 0 && (
        <ul class="rows">
          {results.map(({ recording, snippet, matches, missing_word }) => {
            const first = matches[0] ?? { start_ms: 0 };
            return (
              <li key={recording.id}>
                <Link
                  class="result"
                  to={{ recording: recording.id, query: value.query, at: first.start_ms }}
                  isCurrent={recording.id === current}
                >
                  <span>
                    <span class="when">{fullNameOf(recording)}</span>
                    <span>
                      {snippetPieces(snippet, matches).map(({ text, found }) =>
                        found ? <mark>{text}</mark> : text,
                      )}
                    </span>
                    {missing_word && <span class="secondary">"{missing_word}" wasn't found here.</span>}
                    <span class="secondary time">At {momentOf(first, recording.duration_ms)}</span>
                  </span>
                  <Icon name="right" />
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </>
  );
}
