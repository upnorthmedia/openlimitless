import { useRef } from "preact/hooks";
import { useAnswer, useEvery } from "../server.ts";
import { moment } from "../text.ts";
import { Problem, Section, useFew } from "./section.tsx";
import { one } from "./work.ts";

interface Change {
  id: string;
  changed_at: string;
  device_name: string;
  action: "code_made" | "device_revoked" | "tool_revoked" | "job_retried" | "backup_asked";
  subject: string | null;
}

/** Who changed what, and when. */
export function Changes({ changes }: { changes: number }) {
  const [answer, askAgain] = useAnswer<{ changes: Change[] }>("/v1/changes", changes);
  useEvery(30, askAgain);
  const heading = useRef<HTMLHeadingElement>(null);
  const [shown, more] = useFew(answer.state === "ready" ? answer.value.changes : [], "changes", heading);
  // Nobody misses a list that has never had anything in it.
  if (!shown.length && answer.state !== "refused") return null;
  return (
    <Section title="Recent changes" heading={heading}>
      {answer.state === "refused" && <Problem askAgain={askAgain}>Can't show what was changed.</Problem>}
      <ul class="rows">
        {shown.map((change) => (
          <li key={change.id} class="item">
            <div>
              <p>{done(change)}</p>
              <p class="secondary">
                {change.device_name}, {moment(new Date(change.changed_at))}
              </p>
            </div>
          </li>
        ))}
      </ul>
      {more}
    </Section>
  );
}

function done({ action, subject }: Change): string {
  switch (action) {
    case "code_made":
      return "Made a pairing code";
    case "device_revoked":
    case "tool_revoked":
      return `Revoked ${subject}`;
    case "job_retried":
      return `Tried the ${one(subject ?? "")} again`;
    case "backup_asked":
      return "Asked for a backup";
  }
}
