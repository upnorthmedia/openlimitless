/** Plays one recording. The page watches `now`. */

import { Store } from "./store.ts";

interface Now {
  milliseconds: number;
  isPlaying: boolean;
  /** Whether anything was played or looked for yet. Before that, no word is the one being spoken. */
  isPlaced: boolean;
  isBroken: boolean;
  /** Counts explicit requests to play, even from the same moment. */
  asked: number;
}

export class Player {
  readonly now = new Store<Now>({
    milliseconds: 0,
    isPlaying: false,
    isPlaced: false,
    isBroken: false,
    asked: 0,
  });
  lengthMs: number;
  readonly #audio = new Audio();
  readonly #recording: string;
  /** Where to go, until the browser is there. */
  #wanted: number | null = null;
  #frame = 0;

  constructor(recording: string, lengthMs: number) {
    this.#recording = recording;
    this.lengthMs = lengthMs;
    const audio = this.#audio;
    audio.preload = "metadata";
    audio.src = this.#address();
    audio.addEventListener("loadedmetadata", () => {
      if (this.#wanted !== null) audio.currentTime = this.#wanted / 1000;
    });
    audio.addEventListener("seeked", () => {
      if (!audio.seeking) this.#wanted = null;
      this.#look();
    });
    audio.addEventListener("play", () => {
      this.#set({ isPlaying: true, isPlaced: true });
      this.#follow();
    });
    audio.addEventListener("pause", () => this.#set({ isPlaying: false }));
    // Animation frames stop while the page is hidden, and this event does not.
    audio.addEventListener("timeupdate", this.#look);
    audio.addEventListener("error", () => this.#set({ isPlaying: false, isBroken: true }));
  }

  play(): void {
    this.#set({ asked: this.now.value.asked + 1 });
    this.#start();
  }

  pause(): void {
    this.#audio.pause();
  }

  seek(milliseconds: number): void {
    const wanted = Math.min(Math.max(Math.round(milliseconds), 0), this.lengthMs);
    this.#wanted = wanted;
    if (this.#audio.readyState >= HTMLMediaElement.HAVE_METADATA) this.#audio.currentTime = wanted / 1000;
    this.#set({ milliseconds: wanted, isPlaced: true });
  }

  playFrom(milliseconds: number): void {
    this.seek(milliseconds);
    this.play();
  }

  /** A recording grows while the pendant is still sending it. This picks up the longer file at the same place. */
  grow(lengthMs: number): void {
    if (lengthMs === this.lengthMs) return;
    this.lengthMs = lengthMs;
    const { isPlaying } = this.now.value;
    this.loadAgain();
    if (isPlaying) this.#start();
  }

  close(): void {
    this.#audio.pause();
    this.#audio.removeAttribute("src");
    this.#audio.load();
  }

  /** Asks for the audio anew and stays at the same place. */
  loadAgain(): void {
    this.#wanted = this.now.value.milliseconds;
    this.#audio.src = this.#address();
    this.#set({ isBroken: false });
  }

  #start(): void {
    if (this.now.value.isBroken) this.loadAgain();
    this.#audio.play().catch((error: Error) => {
      // Pausing or loading something else before the sound starts is no failure, and neither is a
      // browser that waits for a press. The error event reports what cannot be played.
      if (!["AbortError", "NotAllowedError", "NotSupportedError"].includes(error.name)) throw error;
    });
  }

  /** MP4, because Safari seeks to the wrong place in the Ogg file. Every browser plays this one. */
  #address(): string {
    // Chrome keeps playing what it has of an address, whatever Cache-Control says. The server ignores the length.
    return `/v1/recordings/${encodeURIComponent(this.#recording)}/audio?format=mp4&length=${this.lengthMs}`;
  }

  #follow = (): void => {
    // Loading a longer file pauses and plays between two frames, and the old round would go on beside the new one.
    cancelAnimationFrame(this.#frame);
    this.#look();
    if (!this.#audio.paused) this.#frame = requestAnimationFrame(this.#follow);
  };

  #look = (): void => {
    if (this.#wanted === null && this.#audio.readyState >= HTMLMediaElement.HAVE_METADATA) {
      this.#set({ milliseconds: Math.min(Math.round(this.#audio.currentTime * 1000), this.lengthMs) });
    }
  };

  #set(change: Partial<Now>): void {
    const old = this.now.value;
    if (Object.entries(change).some(([key, value]) => old[key as keyof Now] !== value)) {
      this.now.set({ ...old, ...change });
    }
  }
}
