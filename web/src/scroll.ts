/** Tells the page's own scrolling from somebody's. */

let movingUntil = 0;
/** Where the page sent itself, until somebody scrolls. */
let goal: number | null = null;
/** How far from there it was at the last scroll. */
let left = 0;

function moving(top: number, behavior: ScrollBehavior): void {
  movingUntil = performance.now() + (behavior === "smooth" ? 1000 : 100);
  goal = top;
  left = Math.abs(goal - scrollY);
}

/** Whether this scroll brought the page nearer to its goal. Browsers stop within a pixel of it. */
function comesNearer(): boolean {
  if (goal === null) return false;
  const before = left;
  left = Math.abs(goal - scrollY);
  return left <= Math.max(before, 1);
}

export function scrollPage(top: number): void {
  moving(top, "instant");
  scrollTo({ top, behavior: "instant" });
}

/** Brings something to the middle of the screen, unless it can be seen already. */
export function show(element: Element, behavior: ScrollBehavior): void {
  // The player covers this much of the page. styles.css sets it, so that Tab stops below it too.
  const covered = Number.parseFloat(getComputedStyle(element).scrollMarginTop);
  const { top, bottom } = element.getBoundingClientRect();
  if (top >= covered && bottom <= innerHeight * 0.85) return;
  const isStill = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const chosen = isStill ? "instant" : behavior;
  moving(scrollY + (top - covered + bottom - innerHeight) / 2, chosen);
  element.scrollIntoView({ block: "center", behavior: chosen });
}

/**
 * Makes a change that is drawn at once, and leaves the line somebody is reading where it is. A browser does
 * this by itself for what is at its top edge, but the player covers that, and names come between the lines.
 */
export function withoutMoving(change: () => void): void {
  const { style } = document.documentElement;
  const line = scrollY > 0 && [...document.querySelectorAll(".transcript li > p")].find(isReadable);
  if (!line) {
    change();
    return;
  }
  const before = line.getBoundingClientRect().top;
  style.overflowAnchor = "none";
  change();
  // Preact draws in a microtask too, which it has asked for by now.
  queueMicrotask(() => {
    const moved = line.isConnected ? line.getBoundingClientRect().top - before : 0;
    if (Math.abs(moved) >= 1) scrollPage(scrollY + moved);
  });
  // Not sooner, or the browser would make up for the same change once more.
  requestAnimationFrame(() => {
    style.overflowAnchor = "";
  });
}

function isReadable(words: Element): boolean {
  const covered = Number.parseFloat(getComputedStyle(words.parentElement ?? words).scrollMarginTop);
  return words.getBoundingClientRect().bottom > covered;
}

/** Calls back when somebody scrolls the page, also while it scrolls by itself. */
export function onScroll(act: () => void): () => void {
  const somebody = () => {
    goal = null;
    act();
  };
  const leaving = new AbortController();
  const rules = { passive: true, signal: leaving.signal };
  addEventListener("wheel", somebody, rules);
  addEventListener("touchmove", somebody, rules);
  // Keys, the scroll bar and moving the focus have no event of their own.
  const scrolled = () => {
    const now = performance.now();
    const isOnItsWay = comesNearer();
    // How long the page takes depends on the browser and on how far it goes: Chrome can need 1.3 seconds.
    if (now <= movingUntil) movingUntil = Math.max(movingUntil, now + 250);
    // A busy computer can stop for longer than that on the way, and then the page still goes there.
    else if (!isOnItsWay) somebody();
  };
  addEventListener("scroll", scrolled, rules);
  return () => leaving.abort();
}
