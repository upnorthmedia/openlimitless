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
  const { act, problem, setProblem } = useAction();
  useEvery(5, askAgain);

  async function retry({ id, kind }: Failed): Promise<void> {
    const outcome = await act("POST", `/v1/jobs/${encodeURIComponent(id)}/retry`);
    if (!outcome || outcome.state === "no answer") return;
    if (outcome.state === "done") setSaid(`Your server will try the ${one(kind)} again.`);
    // Somebody else was first, or newer work does the same.
    else if (["not_failed", "not_found"].includes(outcome.code))
      setSaid(`The ${one(kind)} needs no other try.`);
    else return setProblem("Can't try that again.");
    heading.current?.focus();
    onChange();
  }

  return (
    <Section title="Jobs" said={said} heading={heading}>
      {answer.state === "asking" && <Waiting>Loading jobs</Waiting>}
      {answer.state === "refused" && <Problem askAgain={askAgain}>Can't show your server's jobs.</Problem>}
      {answer.state === "ready" && (
        <>
          <Line waiting={answer.value.waiting} />
          {problem && <Problem>{problem}</Problem>}
          {answer.value.failed_count > 0 && <FailedJobs {...answer.value} retry={retry} />}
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

function FailedJobs({
  failed,
  failed_count,
  retry,
}: Omit<Queue, "waiting"> & { retry: (job: Failed) => void }) {
  const [shown, more] = useFew(failed, "failed jobs");
  return (
    <div class="failed">
      <h3 class="state">
        <Icon name="alert" />
        {failed_count === 1 ? "1 job failed" : `${failed_count.toLocaleString()} jobs failed`}
      </h3>
      <ul class="rows">
        {shown.map((job) => (
          <li key={job.id}>
            <Row job={job} retry={() => retry(job)} />
          </li>
        ))}
      </ul>
      {more}
      {!more && failed.length < failed_count && (
        <p class="secondary">These are the newest {failed.length}.</p>
      )}
    </div>
  );
}

function Row({ job, retry }: { job: Failed; retry: () => void }) {
  const { kind, failed_at, error, day, recording } = job;
  const name = capital(one(kind));
  const of = recording ? whichOf(recording) : day && dateOf(day);
  return (
    <div class="item">
      <div>
        <h4>{name}</h4>
        {of && (
          <p class="secondary">
            {recording ? (
              <Link class="link" to={{ recording: recording.id }}>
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
      {error && <Details>{error}</Details>}
    </div>
  );
}

function whichOf({ started_at, first_page }: NonNullable<Failed["recording"]>): string {
  return started_at ? capital(moment(new Date(started_at))) : `Recording ${first_page}`;
}

/** A day such as 2026-12-25, which has no time zone and would be read as midnight in London. */
function dateOf(day: string): string {
  return new Date(`${day}T12:00:00`).toLocaleDateString(undefined, { dateStyle: "medium" });
}
