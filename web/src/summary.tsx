import { Icon } from "./icon.tsx";
import type { Player } from "./player.ts";
import type { Summary } from "./server.ts";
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
  summary: { status, title, summary, action_items },
  language,
  lengthMs,
  player,
}: {
  summary: Summary;
  language: string | undefined;
  lengthMs: number;
  player: Player;
}) {
  if (status === "failed") return <NotWritten what="a summary" />;
  if (!title) return null;
  return (
    <>
      <section class="summary" lang={language}>
        <h2>{title}</h2>
        <p>{summary}</p>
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
