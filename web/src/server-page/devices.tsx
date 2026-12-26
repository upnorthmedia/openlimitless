import { useEffect, useRef, useState } from "preact/hooks";
import { Icon } from "../icon.tsx";
import { Waiting } from "../message.tsx";
import { type Me, useAnswer, useEvery } from "../server.ts";
import { moment } from "../text.ts";
import { type Code, Pairing } from "./pairing.tsx";
import { type Part, Problem, Section, useAction } from "./section.tsx";

interface Device {
  id: string;
  name: string;
  platform: string;
  paired_at: string;
  last_seen_at: string | null;
}

export function Devices({ me, changes, onChange }: Part & { me: Me }) {
  const [code, setCode] = useState<Code | null>(null);
  const [asked, setAsked] = useState<string | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const [answer, askAgain] = useAnswer<{ devices: Device[] }>("/v1/devices", changes);
  const heading = useRef<HTMLHeadingElement>(null);
  const pair = useRef<HTMLButtonElement>(null);
  const { act, problem, setProblem, silence } = useAction();
  const devices = answer.state === "ready" ? answer.value.devices : null;
  useEvery(code ? 3 : 30, askAgain);

  const paired = code && devices?.find(({ id }) => !code.known.includes(id));
  useEffect(() => {
    if (!paired) return;
    setCode(null);
    setSaid(`${paired.name} is paired.`);
    heading.current?.focus();
  }, [paired?.id]);

  async function show(): Promise<void> {
    const outcome = await act<Omit<Code, "known" | "ends">>("POST", "/v1/pairing-codes");
    if (outcome?.state === "done") {
      const ends = Date.now() + outcome.value.expires_in_seconds * 1000;
      setCode({ ...outcome.value, ends, known: devices?.map(({ id }) => id) ?? [] });
      setSaid(null);
      onChange();
    } else if (outcome?.state === "refused") {
      setProblem(outcome.code === "no_address" ? "no_address" : "Can't make a pairing code.");
    }
  }

  function hide(): void {
    setCode(null);
    // The button comes back with the next drawing.
    requestAnimationFrame(() => pair.current?.focus());
  }

  function settle({ name }: Device): void {
    setAsked(null);
    // The server ends the code too, because whoever had the device may have seen it.
    setCode(null);
    setSaid(`${name} no longer has access.`);
    heading.current?.focus();
    onChange();
  }

  return (
    <Section title="Devices" said={said} heading={heading}>
      {answer.state === "asking" && <Waiting>Loading devices</Waiting>}
      {answer.state === "refused" && <Problem askAgain={askAgain}>Can't show your devices.</Problem>}
      {devices && (
        <ul class="rows">
          {devices.map((device) => (
            <li key={device.id}>
              <Row
                device={device}
                isThis={device.id === me.device.id}
                isAsked={device.id === asked}
                ask={(isAsked) => setAsked(isAsked ? device.id : null)}
                settle={() => settle(device)}
              />
            </li>
          ))}
        </ul>
      )}
      {silence}
      {problem === "no_address" ? <NoAddress /> : problem && <Problem>{problem}</Problem>}
      {code ? (
        <Pairing code={code} renew={show} hide={hide} />
      ) : (
        devices && (
          <button type="button" class="button" ref={pair} onClick={show}>
            Pair a device
          </button>
        )
      )}
    </Section>
  );
}

function NoAddress() {
  return (
    <p role="alert" class="state">
      <Icon name="alert" />
      <span>
        Your server doesn't know the address your devices reach it at. Open this page at your server's https
        address, or set <code>OPENLIMITLESS_PUBLIC_URL</code> on your server.
      </span>
    </p>
  );
}

interface RowProperties {
  device: Device;
  isThis: boolean;
  isAsked: boolean;
  ask: (isAsked: boolean) => void;
  /** Called when it has no access any more. */
  settle: () => void;
}

function Row({ device, isThis, isAsked, ask, settle }: RowProperties) {
  const { id, name, platform, paired_at, last_seen_at } = device;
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
    const means = `${name} may still have access.`;
    const outcome = await act("DELETE", `/v1/devices/${encodeURIComponent(id)}`, means);
    if (!outcome) return;
    // Not found is what it says of a device that somebody else has revoked.
    if (outcome.state === "done" || outcome.code === "not_found") settle();
    else setProblem(`${name} still has access.`);
  }

  const paired = `Paired ${moment(new Date(paired_at))}`;
  const seen = last_seen_at && `Last seen ${moment(new Date(last_seen_at))}`;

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
        <p id={`means-${id}`}>
          {platform === "web"
            ? "It's signed out at once. Signing in again takes a new code."
            : "It can't back up to your server until you pair it again. What it has backed up stays on your server. The rest is only on the device."}
        </p>
        <div class="secondary">
          {seen && <p>{seen}</p>}
          <p>{paired}</p>
        </div>
        <div class="choices">
          <button type="button" class="button primary" onClick={revoke}>
            Revoke device
          </button>
          <button type="button" class="button" ref={keep} onClick={leave}>
            Keep device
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
        <p class="secondary">{isThis ? "This browser" : (seen ?? paired)}</p>
      </div>
      {!isThis && (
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
