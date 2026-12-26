/** Tells the page's own scrolling from somebody's. */

let movingUntil = 0;

function moving(behavior: ScrollBehavior): void {
  movingUntil = performance.now() + (behavior === "smooth" ? 1000 : 100);
}

export function scrollPage(top: number): void {
  moving("instant");
  scrollTo({ top, behavior: "instant" });
}

/** Brings something to the middle of the screen, unless it can be seen already. */
export function show(element: Element, behavior: ScrollBehavior): void {
  // The player covers this much of the page. styles.css sets it, so that Tab stops below it too.
  const covered = Number.parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop) || 0;
  const { top, bottom } = element.getBoundingClientRect();
  if (top >= covered && bottom <= innerHeight * 0.85) return;
  const isStill = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const chosen = isStill ? "instant" : behavior;
  moving(chosen);
  element.scrollIntoView({ block: "center", behavior: chosen });
}

/** Calls back when somebody scrolls the page, also while it scrolls by itself. */
export function onScroll(act: () => void): () => void {
  const leaving = new AbortController();
  const rules = { passive: true, signal: leaving.signal };
  addEventListener("wheel", act, rules);
  addEventListener("touchmove", act, rules);
  // Keys, the scroll bar and moving the focus have no event of their own.
  addEventListener("scroll", () => performance.now() > movingUntil && act(), rules);
  return () => leaving.abort();
}
