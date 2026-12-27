import { useRef, useState } from "preact/hooks";
import { Waiting } from "../message.tsx";
import { useAnswer, useEvery } from "../server.ts";
import { moment } from "../text.ts";
import { Revocable } from "./revocable.tsx";
import { type Part, Problem, Section } from "./section.tsx";

interface ToolToken {
  id: string;
  name: string;
  made_at: string;
  last_used_at: string | null;
}

const GUIDE = "https://github.com/upnorthmedia/openlimitless/blob/main/docs/mcp.md#let-a-tool-in";

/** What can read the recordings without being a device, so that revoking a computer doesn't stop it. */
export function Tools({ changes, onChange }: Part) {
  const [asked, setAsked] = useState<string | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const [answer, askAgain] = useAnswer<{ tool_tokens: ToolToken[] }>("/v1/tool-tokens", changes);
  const heading = useRef<HTMLHeadingElement>(null);
  const tools = answer.state === "ready" ? answer.value.tool_tokens : null;
  useEvery(30, askAgain);

  function settle({ name }: ToolToken): void {
    setAsked(null);
    setSaid(`${name} no longer has access.`);
    heading.current?.focus();
    onChange();
  }

  return (
    <Section title="Tools" said={said} heading={heading}>
      {answer.state === "asking" && <Waiting>Loading tools</Waiting>}
      {answer.state === "refused" && <Problem askAgain={askAgain}>Can't show your tools.</Problem>}
      {tools && tools.length > 0 && (
        <ul class="rows">
          {tools.map((tool) => (
            <li key={tool.id}>
              <Row
                tool={tool}
                isAsked={tool.id === asked}
                ask={(isAsked) => setAsked(isAsked ? tool.id : null)}
                settle={() => settle(tool)}
              />
            </li>
          ))}
        </ul>
      )}
      {tools && (
        <>
          {tools.length ? (
            <p class="secondary">
              Each can read every recording until you revoke it. Revoking the device it's on isn't enough.
            </p>
          ) : (
            <p>No tool, such as Claude, can read your recordings.</p>
          )}
          <p class="secondary">
            You let one in with a command on your server.{" "}
            <a class="link" href={GUIDE}>
              The tools guide
            </a>{" "}
            has the steps.
          </p>
        </>
      )}
    </Section>
  );
}

interface RowProperties {
  tool: ToolToken;
  isAsked: boolean;
  ask: (isAsked: boolean) => void;
  settle: () => void;
}

function Row({ tool: { id, name, made_at, last_used_at }, ...row }: RowProperties) {
  const used = last_used_at ? `Last used ${moment(new Date(last_used_at))}` : "Not used yet";
  return (
    <Revocable
      id={id}
      name={name}
      list="/v1/tool-tokens"
      kind="tool"
      about={used}
      facts={[used, `Let in ${moment(new Date(made_at))}`]}
      means="It can't read your recordings any more until you let it in again. What it has already read stays in its conversations."
      {...row}
    />
  );
}
