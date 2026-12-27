import type { RefObject } from "preact";
import { useRef, useState } from "preact/hooks";
import { Icon } from "../icon.tsx";
import { Link } from "../link.tsx";
import { Waiting } from "../message.tsx";
import { useAnswer, useEvery } from "../server.ts";
import { capital, moment } from "../text.ts";
import { Details, type Part, Problem, Section, useAction, useFew } from "./section.tsx";
import { many, one } from "./work.ts";

interface Failed {
  id: string;
  kind: string;
  failed_at: string;
  error: string | null;
  /** The day of a recap. */
  day: string | null;
  recording: { id: string; first_page: number; started_at: string | null } | null;
}

interface Queue {
  waiting: { kind: string; waiting: number; running: number }[];
  /** Newest first, and not all of them where there are very many. */
  failed: Failed[];
  failed_count: number;
}

export function Jobs({ changes, onChange }: Part) {
  const [said, setSaid] = useState<string | null>(null);
  const [answer, askAgain] = useAnswer<Queue>("/v1/jobs", changes);
  const heading = useRef<HTMLHeadingElement>(null);
  useEvery(5, askAgain);

  function settle(said: string): void {
    setSaid(said);
    heading.current?.focus();
    onChange();
  }

  const failures = answer.state === "ready" ? answer.value.failed_count : 0;
  return (
    <Section title="Jobs" said={said} heading={heading} trouble={failures ? failed(failures) : null}>
      {answer.state === "asking" && <Waiting>Loading jobs</Waiting>}
      {answer.state === "refused" && <Problem askAgain={askAgain}>Can't show your server's jobs.</Problem>}
      {answer.state === "ready" && (
        <>
          <Line waiting={answer.value.waiting} />
          {failures > 0 && <FailedJobs {...answer.value} heading={heading} settle={settle} />}
        </>
      )}
    </Section>
  );
}

function Line({ waiting }: Pick<Queue, "waiting">) {
  if (!waiting.length) return <p class="secondary">Nothing is waiting.</p>;
  return (
    <dl class="rows facts">
      {waiting.map(({ kind, waiting, running }) => (
        <div key={kind}>
          <dt>{capital(many(kind))}</dt>
          <dd>
            {[
              running && `${running.toLocaleString()} running`,
              waiting && `${waiting.toLocaleString()} waiting`,
            ]
              .filter(Boolean)
              .join(", ")}
          </dd>
        </div>
      ))}
    </dl>
  );
}

function failed(count: number): string {
  return count === 1 ? "1 job failed" : `${count.toLocaleString()} jobs failed`;
}

interface FailedProperties extends Omit<Queue, "waiting">, Settles {
  heading: RefObject<HTMLHeadingElement | null>;
}

function FailedJobs({ failed: jobs, failed_count, heading, settle }: FailedProperties) {
  const [shown, more] = useFew(jobs, "failed jobs", heading);
  return (
    <div class="failed">
      <h3 class="state">
        <Icon name="alert" />
        {failed(failed_count)}
      </h3>
      <ul class="rows">
        {shown.map((job) => (
          <li key={job.id}>
            <Row job={job} settle={settle} />
          </li>
        ))}
      </ul>
      {more}
      {!more && jobs.length < failed_count && <p class="secondary">These are the newest {jobs.length}.</p>}
    </div>
  );
}

interface Settles {
  /** Says what has become of a job that isn't in the list any more. */
  settle: (said: string) => void;
}

function Row({ job, settle }: { job: Failed } & Settles) {
  const { id, kind, failed_at, error, day, recording } = job;
  const { act, problem, setProblem, silence } = useAction();

  async function retry(): Promise<void> {
    const outcome = await act("POST", `/v1/jobs/${encodeURIComponent(id)}/retry`);
    if (!outcome) return;
    if (outcome.state === "done") settle(`Your server will try the ${one(kind)} again.`);
    // Somebody else was first, or newer work does the same.
    else if (["not_failed", "not_found"].includes(outcome.code))
      settle(`The ${one(kind)} needs no other try.`);
    else setProblem("Can't try that again.");
  }

  const name = capital(one(kind));
  const of = recording ? whichOf(recording) : day && `For ${dateOf(day)}`;
  return (
    <div class="item">
      <div>
        <h4>{name}</h4>
        {of && (
          <p class="secondary">
            {recording ? (
              <Link class="link" id={`from-${id}`} to={{ recording: recording.id }}>
                {of}
              </Link>
            ) : (
              of
            )}
          </p>
        )}
        <p class="secondary">Failed {moment(new Date(failed_at))}</p>
      </div>
      <button
        type="button"
        class="button"
        aria-label={["Try again", name, of].filter(Boolean).join(", ")}
        onClick={retry}
      >
        Try again
      </button>
      {silence}
      {problem && <Problem>{problem}</Problem>}
      {error && <Details>{error}</Details>}
    </div>
  );
}

function whichOf({ started_at, first_page }: NonNullable<Failed["recording"]>): string {
  return `Recording ${started_at ? `from ${moment(new Date(started_at))}` : first_page}`;
}

/** A day such as 2026-12-25, which has no time zone and would be read as midnight in London. */
function dateOf(day: string): string {
  return new Date(`${day}T12:00:00`).toLocaleDateString(undefined, { dateStyle: "medium" });
}
