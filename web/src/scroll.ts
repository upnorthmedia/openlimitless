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
