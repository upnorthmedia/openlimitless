import { useCallback, useState } from "preact/hooks";
import { Icon } from "./icon.tsx";
import type { Player } from "./player.ts";
import { useStore } from "./store.ts";
import { clock } from "./text.ts";

const SKIP_MS = 15_000;

export function PlayerBar({ player, lengthMs }: { player: Player; lengthMs: number }) {
  const isPlaying = useStore(player.now, (now) => now.isPlaying);
  // The list says 34 sec for 33.8, so the end is 0:34 here too.
  const end = Math.round(lengthMs / 1000);
  const seconds = useStore(player.now, ({ milliseconds }) =>
    milliseconds < lengthMs ? Math.floor(milliseconds / 1000) : end,
  );
  /** Where the slider is held. The audio goes there when it is let go. */
  const [held, setHeld] = useState<number | null>(null);
  const at = clock((held ?? seconds) * 1000, lengthMs);
  const skip = (by: number) => player.seek(player.now.value.milliseconds + by);
  return (
    <section class="player" aria-label="Player">
      <div class="buttons">
        <button type="button" aria-label="Back 15 seconds" onClick={() => skip(-SKIP_MS)}>
          <Icon name="back" />
        </button>
        <button
          type="button"
          class="play"
          aria-label={isPlaying ? "Pause" : "Play"}
          onClick={() => (isPlaying ? player.pause() : player.play())}
        >
          <Icon name={isPlaying ? "pause" : "play"} />
        </button>
        <button type="button" aria-label="Forward 15 seconds" onClick={() => skip(SKIP_MS)}>
          <Icon name="forward" />
        </button>
      </div>
      <div class="position">
        <span class="time">{at}</span>
        <input
          type="range"
          min={0}
          max={end}
          value={held ?? seconds}
          aria-label="Position"
          aria-valuetext={at}
          onInput={useCallback((event) => setHeld(event.currentTarget.valueAsNumber), [])}
          onChange={(event) => {
            player.seek(event.currentTarget.valueAsNumber * 1000);
            setHeld(null);
          }}
        />
        <span class="time">{clock(end * 1000, lengthMs)}</span>
      </div>
    </section>
  );
}
