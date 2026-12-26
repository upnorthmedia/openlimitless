import { useEffect, useRef, useState } from "preact/hooks";
import { Icon } from "../icon.tsx";
import { Waiting } from "../message.tsx";
import { useAnswer, useEvery } from "../server.ts";
import { capital, moment } from "../text.ts";
import { Details, type Part, Problem, Section, useAction } from "./section.tsx";

interface Runs {
  state: "none" | "ok" | "failed" | "late";
  /** When somebody asked for the one that hasn't begun. */
  asked_at: string | null;
  running_since: string | null;
  last: { started_at: string; finished_at: string; restores: boolean; error: string | null } | null;
  last_passed: { started_at: string; checked_at: string } | null;
  every_hours: number;
  keep: number;
}

/** How long the backup service may take to begin. It looks every 5 seconds. */
const TO_BEGIN = 30_000;

const GUIDE = "https://github.com/upnorthmedia/openlimitless/blob/main/docs/backups.md#put-a-backup-back";

export function Backups({ changes, onChange }: Part) {
  const [answer, askAgain] = useAnswer<Runs>("/v1/backups", changes);
  const newest = useRef(answer);
  newest.current = answer;
  // What the server said when it took a request, which holds until it says more.
  const [taken, setTaken] = useState<{ runs: Runs; after: typeof answer } | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const { act, problem, setProblem, silence } = useAction();
  const runs = taken?.after === answer ? taken.runs : answer.state === "ready" ? answer.value : null;
  const isUnderWay = Boolean(runs?.asked_at || runs?.running_since);
  useEvery(isUnderWay ? 2 : 30, askAgain);
  const said = useProgress(runs, isUnderWay);

  // A backup holds what everyone on the server has, so only its owner is told about them.
  if (answer.state === "refused" && answer.error.code === "not_server_owner") return null;

  async function backUp(): Promise<void> {
    const outcome = await act<Runs>("POST", "/v1/backups");
    if (outcome?.state === "refused") setProblem("Can't ask for a backup.");
    if (outcome?.state !== "done") return;
    setTaken({ runs: outcome.value, after: newest.current });
    heading.current?.focus();
    onChange();
  }

  const hasFailed = Boolean(runs?.last && !runs.last.restores);
  const isLate = runs?.state === "late" && !isUnderWay;
  const trouble = hasFailed ? "The last backup failed" : isLate ? "The next backup is late" : null;
  const [last, passed] = [hasFailed ? runs?.last_passed : runs?.last, runs?.last_passed];
  return (
    <Section title="Backups" said={said} heading={heading} trouble={trouble}>
      {answer.state === "asking" && <Waiting>Loading backups</Waiting>}
      {answer.state === "refused" && <Problem askAgain={askAgain}>Can't show your backups.</Problem>}
      {runs && (
        <>
          {trouble && <Trouble title={trouble} last={runs.last} />}
          <dl class="rows facts">
            <div>
              <dt>{hasFailed ? "Last good backup" : "Last backup"}</dt>
              <dd>{last ? capital(moment(new Date(last.started_at))) : "None yet"}</dd>
            </div>
            <div>
              <dt>Restore check passed</dt>
              <dd>{passed ? capital(moment(new Date(passed.checked_at))) : "Not yet"}</dd>
            </div>
          </dl>
          {silence}
          {problem && <Problem>{problem}</Problem>}
          {!isUnderWay && (
            <button type="button" class="button" onClick={backUp}>
              Back up now
            </button>
          )}
          <p class="secondary">
            Your server makes a backup {often(runs.every_hours)} and keeps the last {runs.keep}. Unless you
            chose a folder for them, they're on the same disk as your recordings and would be lost with it.
          </p>
          <p class="secondary">
            You restore one with a command on your server.{" "}
            <a class="link" href={GUIDE}>
              The backup guide
            </a>{" "}
            has the steps.
          </p>
        </>
      )}
    </Section>
  );
}

function Trouble({ title, last }: { title: string; last: Runs["last"] }) {
  return (
    <div role="alert" class="trouble">
      <h3 class="state">
        <Icon name="alert" />
        {title}
      </h3>
      {!last || last.restores ? (
        <p>Check that the backup service is running on your server.</p>
      ) : (
        <p>It failed {moment(new Date(last.finished_at))}. Your server tries again by itself.</p>
      )}
      {last?.error && <Details>{last.error}</Details>}
    </div>
  );
}

/** What has become of a backup that this page saw begin, or that somebody asked for. */
function useProgress(runs: Runs | null, isUnderWay: boolean): string | null {
  const [isSlow, setSlow] = useState(false);
  const isAsked = Boolean(runs?.asked_at && !runs.running_since);
  useEffect(() => {
    setSlow(false);
    if (!isAsked) return;
    const timer = setTimeout(() => setSlow(true), TO_BEGIN);
    return () => clearTimeout(timer);
  }, [isAsked]);
  // One that was cut off leaves the last one as it was.
  const lastBefore = useRef<string | null | undefined>(undefined);
  const wasUnderWay = useRef(false);
  if (isUnderWay && !wasUnderWay.current) lastBefore.current = runs?.last?.started_at ?? null;
  wasUnderWay.current = isUnderWay;

  if (!runs) return null;
  if (runs.running_since) return "Your server is making a backup and checking that it restores.";
  if (isSlow) return "Your server hasn't begun the backup. Check that its backup service is running.";
  if (isAsked) return "The backup begins in a few seconds.";
  const isMade = lastBefore.current !== undefined && runs.last?.started_at !== lastBefore.current;
  return isMade && runs.last?.restores ? "The backup is made, and it passed its check." : null;
}

function often(hours: number): string {
  const [count, unit] = hours % 24 ? [hours, "hour"] : [hours / 24, "day"];
  return count === 1 ? `every ${unit}` : `every ${count.toLocaleString()} ${unit}s`;
}
