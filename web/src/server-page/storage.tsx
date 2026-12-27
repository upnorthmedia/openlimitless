import { Waiting } from "../message.tsx";
import { useAnswer, useEvery } from "../server.ts";
import { size } from "../text.ts";
import { Problem, Section } from "./section.tsx";

interface Sizes {
  page_bytes: number;
  audio_bytes: number | null;
  database_bytes: number | null;
}

export function Storage() {
  const [answer, askAgain] = useAnswer<Sizes>("/v1/storage");
  // Adding up a bucket takes a request for every 1,000 files.
  useEvery(300, askAgain);
  return (
    <Section title="Storage">
      {answer.state === "asking" && <Waiting>Loading storage</Waiting>}
      {answer.state === "refused" && <Problem askAgain={askAgain}>Can't show your storage.</Problem>}
      {answer.state === "ready" && <Used {...answer.value} />}
    </Section>
  );
}

function Used({ page_bytes, audio_bytes, database_bytes }: Sizes) {
  return (
    <dl class="rows facts">
      <div>
        <dt>Pages from the pendant</dt>
        <dd>{size(page_bytes)}</dd>
      </div>
      <div>
        <dt>Audio</dt>
        <dd>
          {audio_bytes === null ? "Can't be read. Your server's log has the details." : size(audio_bytes)}
        </dd>
      </div>
      {database_bytes !== null && (
        <div>
          <dt>Database, pages included</dt>
          <dd>{size(database_bytes)}</dd>
        </div>
      )}
    </dl>
  );
}
