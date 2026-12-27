import { useCallback, useEffect, useRef, useState } from "preact/hooks";
import { useAnswer, useEvery } from "../server.ts";
import { timeOfDay } from "../text.ts";

export interface Code {
  /** Tells it from the owner's other codes. It is no secret, as `code` is. */
  id: string;
  code: string;
  address: string;
  /** A row of the QR code in each, with 1 for a dark square. The light edge is part of it. */
  qr: string[];
  expires_in_seconds: number;
  /** When that is, on this device's own clock. */
  ends: number;
}

interface Properties {
  code: Code;
  /** Called with the name of the device that has used the code. */
  welcome: (name: string) => void;
  renew: () => void;
  hide: () => void;
}

/** Give it the code's id as its `key`. */
export function Pairing({ code, welcome, renew, hide }: Properties) {
  const title = useRef<HTMLHeadingElement>(null);
  const [isLate, setLate] = useState(false);
  const [isEnded, setEnded] = useState(false);
  const isOver = isLate || isEnded;
  // Only the server knows whether another code or a revoked device ended this one before its time. It is
  // asked after that time too, because a device can have used the code while this page got no answer.
  const [answer, askAgain] = useAnswer<{ device: { name: string } | null }>(
    isEnded ? null : `/v1/pairing-codes/${encodeURIComponent(code.id)}`,
  );
  const look = useCallback(() => {
    setLate(Date.now() >= code.ends);
    askAgain();
  }, [code.ends, askAgain]);
  useEvery(3, look);
  useEffect(() => title.current?.focus(), []);
  useEffect(() => {
    if (answer.state === "ready" && answer.value.device) welcome(answer.value.device.name);
    if (answer.state === "refused" && answer.error.code === "not_found") setEnded(true);
  }, [answer]);

  return (
    <div class="pairing">
      <h3 ref={title} tabIndex={-1}>
        {isOver ? "This code has ended" : "Pair a device"}
      </h3>
      {!isOver && <QrCode rows={code.qr} />}
      <div>
        {isOver ? (
          <p>A code works once, for 10 minutes. Making another one ends it, and so does revoking a device.</p>
        ) : (
          <>
            <p>In the iPhone app, open Settings, tap the row under Server, then tap Scan QR code.</p>
            <p>You can also type the address and the code there. In a browser, open the address first.</p>
            <dl class="typed">
              <dt>Address</dt>
              <dd>
                <code>{code.address}</code>
              </dd>
              <dt>Code</dt>
              <dd>
                <code>{code.code}</code>
              </dd>
            </dl>
            <p class="secondary">It works once, until {timeOfDay(new Date(code.ends))}.</p>
          </>
        )}
        <div class="choices">
          {isOver && (
            <button type="button" class="button" onClick={renew}>
              Make a new code
            </button>
          )}
          <button type="button" class="button" onClick={hide}>
            {isOver ? "Close" : "Hide code"}
          </button>
        </div>
      </div>
    </div>
  );
}

function QrCode({ rows }: { rows: string[] }) {
  // One path of flat pieces, because a square for each dot leaves hairlines between them.
  const path = rows
    .flatMap((row, y) =>
      [...row.matchAll(/1+/g)].map(({ 0: { length }, index }) => `M${index} ${y}h${length}v1h-${length}z`),
    )
    .join("");
  return (
    <svg
      class="qr"
      viewBox={`0 0 ${rows.length} ${rows.length}`}
      role="img"
      aria-label="QR code"
      shape-rendering="crispEdges"
    >
      <path d={path} />
    </svg>
  );
}
