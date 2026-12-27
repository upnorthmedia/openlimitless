import { useRef, useState } from "preact/hooks";
import { Icon } from "../icon.tsx";
import { Waiting } from "../message.tsx";
import { type Me, useAnswer, useEvery } from "../server.ts";
import { moment } from "../text.ts";
import { type Code, Pairing } from "./pairing.tsx";
import { Revocable } from "./revocable.tsx";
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
  useEvery(30, askAgain);

  async function show(): Promise<void> {
    const outcome = await act<Omit<Code, "ends">>("POST", "/v1/pairing-codes");
    if (outcome?.state === "done") {
      const ends = Date.now() + outcome.value.expires_in_seconds * 1000;
      setCode({ ...outcome.value, ends });
      setSaid(null);
      onChange();
    } else if (outcome?.state === "refused") {
      setProblem(outcome.code === "no_address" ? "no_address" : "Can't make a pairing code.");
    }
  }

  function welcome(name: string): void {
    setCode(null);
    // It may have signed out since, so whether it has access is for the list to say.
    setSaid(`${name} used your pairing code.`);
    heading.current?.focus();
    askAgain();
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
        <Pairing key={code.id} code={code} welcome={welcome} renew={show} hide={hide} />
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
  settle: () => void;
}

function Row({ device, isThis, ...row }: RowProperties) {
  const { id, name, platform, paired_at, last_seen_at } = device;
  const paired = `Paired ${moment(new Date(paired_at))}`;
  const seen = last_seen_at && `Last seen ${moment(new Date(last_seen_at))}`;
  return (
    <Revocable
      id={id}
      name={name}
      list="/v1/devices"
      kind="device"
      about={isThis ? "This browser" : (seen ?? paired)}
      facts={seen ? [seen, paired] : [paired]}
      means={
        platform === "web"
          ? "It's signed out at once. Signing in again takes a new code."
          : "It can't back up to your server until you pair it again. What it has backed up stays on your server. The rest is only on the device."
      }
      canRevoke={!isThis}
      {...row}
    />
  );
}
