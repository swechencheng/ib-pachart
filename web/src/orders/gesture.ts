/**
 * A press that takes hold of something, pulls it up or down and lets it go. All listeners work in the capture phase
 * of an element around the chart: neither the chart, which would scroll, nor the drawings, which listen further
 * down, ever see a press that is ours.
 */

/** What is in the hand. It is told exactly once how it ends. */
export interface Hold {
  /** How far the pointer is below the place of the press now, in CSS pixels. */
  move(dy: number): void;
  drop(): void;
  /** Also after a click: nothing was pulled. */
  cancel(): void;
}

export interface GestureOptions {
  /** Contains everything that can be grabbed. */
  readonly container: HTMLElement;
  /** What a press takes hold of; null leaves the press to the others. */
  readonly grab: (event: PointerEvent) => Hold | null;
}

export interface Gesture {
  isActive(): boolean;
  /** Tells whether there was something to end. */
  cancel(): boolean;
  dispose(): void;
}

interface Active {
  readonly hold: Hold;
  readonly pointerId: number;
  readonly y: number;
  readonly hasMoved: boolean;
}

/** Nobody holds a pointer still while clicking, and a tick may be a single pixel. */
const MOUSE_SLACK = 3;
const FINGER_SLACK = 8;
/** What the chart and the drawings would react to. */
const HIDDEN_FROM_OTHERS = ["mousedown", "mousemove", "touchstart", "touchmove", "wheel"] as const;

const isStart = (event: PointerEvent): boolean =>
  // On a Mac the control key makes it the second button.
  event.button === 0 && !event.ctrlKey && event.isPrimary;

export function listenToHolds({ container, grab }: GestureOptions): Gesture {
  let active: Active | null = null;
  /** The browser sends the click after the release, when nothing is active any more. */
  let isClickOurs = false;

  const finish = (isDrop: boolean): boolean => {
    if (active === null) return false;
    const { hold, hasMoved } = active;
    active = null;
    if (isDrop && hasMoved) hold.drop();
    else hold.cancel();
    return true;
  };

  const down = (event: PointerEvent): void => {
    const hold = active === null && isStart(event) ? grab(event) : null;
    if (hold !== null) active = { hold, pointerId: event.pointerId, y: event.clientY, hasMoved: false };
    isClickOurs = active !== null;
    if (active === null) return;
    event.stopPropagation();
    // Otherwise a key of the panel that the pointer passes on its way would show what it does.
    if (hold !== null) container.setPointerCapture(event.pointerId);
  };
  const move = (event: PointerEvent): void => {
    if (active === null) return;
    event.stopPropagation();
    if (event.pointerId !== active.pointerId) return;
    if (event.pointerType === "mouse" && event.buttons === 0) {
      finish(false); // the release got lost
      return;
    }
    const dy = event.clientY - active.y;
    const slack = event.pointerType === "mouse" ? MOUSE_SLACK : FINGER_SLACK;
    if (!active.hasMoved && Math.abs(dy) < slack) return;
    active = { ...active, hasMoved: true };
    active.hold.move(dy);
  };
  const end = (event: PointerEvent): void => {
    if (event.pointerId === active?.pointerId) finish(event.type === "pointerup");
  };
  const cancel = (): boolean => finish(false);

  const listeners = new AbortController();
  const options = { capture: true, signal: listeners.signal } as const;
  container.addEventListener("pointerdown", down, options);
  window.addEventListener("pointermove", move, options);
  window.addEventListener("pointerup", end, options);
  window.addEventListener("pointercancel", end, options);
  // Not in the capture phase: a field that loses the focus by the press itself would be heard there too.
  window.addEventListener("blur", cancel, { signal: listeners.signal });
  keepFromOthers(container, { isActive: () => active !== null, isClickOurs: () => isClickOurs, until: listeners.signal });
  return {
    isActive: () => active !== null,
    cancel,
    dispose() {
      cancel();
      listeners.abort();
    },
  };
}

interface Ours {
  readonly isActive: () => boolean;
  readonly isClickOurs: () => boolean;
  readonly until: AbortSignal;
}

/** Whatever belongs to our press reaches neither the chart nor the drawings, and the page does nothing of its own. */
function keepFromOthers(container: HTMLElement, { isActive, isClickOurs, until }: Ours): void {
  const options = { capture: true, signal: until } as const;
  const hide = (event: Event): void => {
    if (isActive()) event.stopPropagation();
  };
  const hideClick = (event: MouseEvent): void => {
    const isFromKeyboard = event.detail === 0;
    if (isClickOurs() && !isFromKeyboard) event.stopPropagation();
  };
  /** An open menu would swallow the release, and the page must not scroll. */
  const refuse = (event: Event): void => {
    if (isActive()) event.preventDefault();
  };
  for (const type of HIDDEN_FROM_OTHERS) container.addEventListener(type, hide, options);
  for (const type of ["click", "dblclick"] as const) container.addEventListener(type, hideClick, options);
  window.addEventListener("contextmenu", refuse, options);
  window.addEventListener("wheel", refuse, { ...options, passive: false });
}
