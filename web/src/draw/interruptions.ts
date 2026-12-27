/**
 * What takes the pointer away in the middle of a gesture. The library does not notice: the drawing would go on
 * following the pointer, and the chart would stay locked.
 */

import { effect, untracked } from "@preact/signals";
import { question } from "../state.ts";
import { isMac } from "./tools.ts";

export interface Gestures {
  /** The pointer that moves or places a drawing, null when there is none. */
  heldBy(): number | null;
  /** Everything goes back to where it was before the gesture. False when nothing was going on. */
  cancel(): boolean;
  /** As if the trader had let go now. */
  finish(): void;
  /** False when no tool was active. */
  putToolAway(): boolean;
}

const MAIN_BUTTON = 0;

export function watchInterruptions(root: HTMLElement, gestures: Gestures): () => void {
  const cancelHeld = (): void => {
    if (gestures.heldBy() !== null) gestures.cancel();
  };
  const watching = new AbortController();
  // In the capture phase, so that the library does not see the event first.
  const options = { capture: true, signal: watching.signal };

  const onPointerDown = ({ pointerId }: PointerEvent): void => {
    if (pointerId !== gestures.heldBy()) cancelHeld();
  };
  // On a Mac the control key makes it the right button, but the library would set a point.
  const hideRightButton = (event: PointerEvent): void => {
    if (event.ctrlKey && isMac()) event.stopPropagation();
  };
  const onPointerMove = ({ pointerId, pointerType, buttons }: PointerEvent): void => {
    if (pointerType === "mouse" && buttons === 0 && pointerId === gestures.heldBy()) gestures.finish();
  };
  const onPointerCancel = ({ pointerId }: PointerEvent): void => {
    if (pointerId === gestures.heldBy()) gestures.cancel();
  };
  // While one button is down another one makes no "pointerdown".
  const onMouseDown = ({ button }: MouseEvent): void => {
    if (button !== MAIN_BUTTON) cancelHeld();
  };
  const onContextMenu = (event: PointerEvent): void => {
    // Android sends it as well when a finger rests for a moment, and that is no right button.
    if (event.pointerType === "touch") return event.preventDefault();
    const wasBusy = gestures.cancel();
    if (gestures.putToolAway() || wasBusy) event.preventDefault();
  };
  const onVisibility = (): void => {
    if (document.hidden) cancelHeld();
  };
  window.addEventListener("pointerdown", onPointerDown, options);
  window.addEventListener("pointermove", onPointerMove, options);
  window.addEventListener("pointercancel", onPointerCancel, options);
  window.addEventListener("mousedown", onMouseDown, options);
  // Not in the capture phase: a field that loses the focus through this very press would count as well.
  window.addEventListener("blur", cancelHeld, { signal: watching.signal });
  root.addEventListener("pointerdown", hideRightButton, options);
  root.addEventListener("contextmenu", onContextMenu, options);
  document.addEventListener("visibilitychange", onVisibility, options);
  const stopWatchingDialogs = effect(() => {
    if (question.value !== null) untracked(cancelHeld);
  });
  return () => {
    watching.abort();
    stopWatchingDialogs();
  };
}
