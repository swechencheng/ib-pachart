/**
 * Whoever presses has aimed a moment before. A press right after something has come or gone was meant for what was
 * there until then: below a message lie the keys of orders, and a question can come up under a finger that taps twice.
 */

/** The second press of a double click comes sooner. */
const AIM_MS = 400;

/** Whether something has changed so shortly before, by `performance.now()`, that a press can still mean what was there. */
export const isRecent = (change: number): boolean => performance.now() - change < AIM_MS;

/** Whether a click can be meant for something that has been there since `since`, by `performance.now()`. */
export function isAimed({ detail }: MouseEvent, since: number): boolean {
  const isFromKeyboard = detail === 0; // it goes where the focus is, not to a place
  return isFromKeyboard || !isRecent(since);
}

/** Something leaves this place. For a moment the place takes the presses itself, and nothing happens. */
export function coverPlace({ left, top, width, height }: DOMRectReadOnly): void {
  const cover = document.createElement("div");
  cover.className = "cover";
  for (const [side, length] of Object.entries({ left, top, width, height })) {
    cover.style.setProperty(`--${side}`, `${length}px`);
  }
  document.body.append(cover);
  setTimeout(() => cover.remove(), AIM_MS);
}
