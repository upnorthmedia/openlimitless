import "./styles.css";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import { Icon } from "../icon.tsx";
import { leaveServer, type Place } from "../place.ts";
import { away, type Me } from "../server.ts";
import { useStore } from "../store.ts";
import { Unreachable } from "../unreachable.tsx";
import { Backups } from "./backups.tsx";
import { Changes } from "./changes.tsx";
import { Devices } from "./devices.tsx";
import { Jobs } from "./jobs.tsx";
import { Troubles } from "./section.tsx";
import { Storage } from "./storage.tsx";
import { Tools } from "./tools.tsx";

/** What the server's owner would otherwise open a terminal for. Restoring a backup stays there. */
export function ServerPage({ me, here }: { me: Me; here: Place }) {
  const title = useRef<HTMLHeadingElement>(null);
  const isAway = useStore(away);
  const [changes, setChanges] = useState(0);
  const onChange = useCallback(() => setChanges((changes) => changes + 1), []);
  useEffect(() => {
    document.title = "Server";
  }, []);
  useLayoutEffect(() => {
    if (here.by !== "address") title.current?.focus({ preventScroll: true });
  }, [here.visit]);
  const part = { changes, onChange };
  return (
    <main class="server-page">
      <div>
        <button type="button" class="back" onClick={leaveServer}>
          <Icon name="left" />
          Recordings
        </button>
        <h1 ref={title} tabIndex={-1}>
          Server
        </h1>
        <Troubles />
      </div>
      {isAway && (
        <Unreachable>
          <p class="secondary">What you see below is from before.</p>
        </Unreachable>
      )}
      <div class="parts">
        <div>
          <Devices me={me} {...part} />
          <Tools {...part} />
          <Storage />
          <Backups {...part} />
        </div>
        <div>
          <Jobs {...part} />
          <Changes changes={changes} />
        </div>
      </div>
    </main>
  );
}
