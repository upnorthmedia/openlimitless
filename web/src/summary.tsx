import { Title } from "./correcting.tsx";
import { Icon } from "./icon.tsx";
import type { Player } from "./player.ts";
import type { ActionItem, Summary } from "./server.ts";
import { momentOf } from "./text.ts";
import { playPressed } from "./transcript.tsx";

/** For something that the server's model gave up on. The words are there without it. */
export function NotWritten({ what }: { what: string }) {
  return (
    <p class="state">
      <Icon name="alert" />
      Your server couldn't write {what}. Check its model settings, then start it again.
    </p>
  );
}

/** What a recording is about and what to do next, above its words. */
export function Summarized({
  title,
  written,
  summary: { status, summary, action_items },
  language,
  lengthMs,
  player,
}: {
  /** The owner's title, or else the model's. */
  title: string | null;
  /** The model's, if the owner corrected it. */
  written: string | null;
  summary: Pick<Summary, "status" | "summary"> & { action_items: readonly ActionItem[] };
  language: string | undefined;
  lengthMs: number;
  player: Player;
}) {
  if (!title) return status === "failed" ? <NotWritten what="a summary" /> : null;
  return (
    <>
      <section class="summary" lang={language}>
        <Title title={title} written={written} />
        {summary && <p>{summary}</p>}
        {status === "failed" && <NotWritten what="a summary" />}
        {action_items.length > 0 && (
          <>
            <h3 lang="en">Action items</h3>
            {/* biome-ignore lint/a11y/useKeyWithClickEvents: with a keyboard, the time beside each one does this. */}
            <ul class="items" onClick={(event) => playPressed(event, player)}>
              {action_items.map((item) => {
                const { text, start_ms } = item;
                const at = momentOf(item, lengthMs);
                return (
                  <li key={`${start_ms} ${text}`}>
                    <button type="button" data-from={start_ms} aria-label={`Play from ${at}`}>
                      {at}
                    </button>
                    <p>
                      <span class="word" data-from={start_ms}>
                        {text}
                      </span>
                    </p>
                  </li>
                );
              })}
            </ul>
          </>
        )}
      </section>
      <h2 class="words">Transcript</h2>
    </>
  );
}

/** Lines that each play from a moment. Nothing when there are none. */
function Moments({
  heading,
  moments,
  lengthMs,
  player,
}: {
  heading: string;
  moments: { text: string; start_ms: number; said_at?: string | null }[];
  lengthMs: number;
  player: Player;
}) {
  if (moments.length === 0) return null;
  return (
    <>
      <h3 lang="en">{heading}</h3>
      {/* biome-ignore lint/a11y/useKeyWithClickEvents: with a keyboard, the time beside each one does this. */}
      <ul class="items" onClick={(event) => playPressed(event, player)}>
        {moments.map((moment) => {
          const { text, start_ms } = moment;
          const at = momentOf(moment, lengthMs);
          return (
            <li key={`${start_ms} ${text}`}>
              <button type="button" data-from={start_ms} aria-label={`Play from ${at}`}>
                {at}
              </button>
              <p>
                <span class="word" data-from={start_ms}>
                  {text}
                </span>
              </p>
            </li>
          );
        })}
      </ul>
    </>
  );
}
