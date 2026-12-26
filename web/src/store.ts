import { useEffect, useState } from "preact/hooks";

/** One value that parts of the page watch. */
export class Store<T> {
  #value: T;
  #watchers = new Set<() => void>();

  constructor(value: T) {
    this.#value = value;
  }

  get value(): T {
    return this.#value;
  }

  set(value: T): void {
    if (Object.is(value, this.#value)) return;
    this.#value = value;
    for (const watcher of [...this.#watchers]) watcher();
  }

  watch(watcher: () => void): () => void {
    this.#watchers.add(watcher);
    return () => this.#watchers.delete(watcher);
  }
}

/** Draws again only when what is picked changes, so a running clock doesn't redraw the page 60 times a second. */
export function useStore<T>(store: Store<T>): T;
export function useStore<T, Part>(store: Store<T>, pick: (value: T) => Part): Part;
export function useStore<T>(store: Store<T>, pick: (value: T) => unknown = (value) => value): unknown {
  const picked = pick(store.value);
  const [, draw] = useState<unknown>(picked);
  useEffect(() => {
    // An updater function, because what is picked could itself be a function.
    const update = () => draw(() => pick(store.value));
    update();
    return store.watch(update);
  }, [store, pick]);
  return picked;
}
