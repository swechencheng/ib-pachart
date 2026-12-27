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
  /** Tells whether there was something to end. */
  cancel(): boolean;
  dispose(): void;
}

/**
 * When a press begins to pull. Nobody holds a pointer still while clicking, and a tick may be a single pixel: hence the
 * slack. Nobody keeps quite level on the way to the side either: hence the slope, the least rise for each pixel aside.
 */
const MOUSE = { slack: 3, slope: 1 / 3 } as const;
const FINGER = { slack: 8, slope: 1 } as const;
/** Of `buttons`. While another button is pressed the browser reports the release of this one only as a move. */
const LEFT = 1;
/** What the chart and the drawings would react to. */
const HIDDEN_FROM_OTHERS = ["mousedown", "mousemove", "touchstart", "touchmove", "wheel"] as const;

export function listenToHolds({ container, grab }: GestureOptions): Gesture {
  const press = createPress(grab);
  /** The browser sends the click after the release, when nothing is active any more. */
  let isClickOurs = false;

  const down = (event: PointerEvent): void => {
    const isNew = press.start(event);
    isClickOurs = press.isActive();
    if (!isClickOurs) return;
    event.stopPropagation();
    // Otherwise a key of the panel that the pointer passes on its way would show what it does.
    if (isNew) container.setPointerCapture(event.pointerId);
  };
  const move = (event: PointerEvent): void => {
    if (!press.isActive()) return;
    event.stopPropagation();
    press.move(event);
  };

  const listeners = new AbortController();
  const options = { capture: true, signal: listeners.signal } as const;
  container.addEventListener("pointerdown", down, options);
  window.addEventListener("pointermove", move, options);
  window.addEventListener("pointerup", press.end, options);
  window.addEventListener("pointercancel", press.end, options);
  // Not in the capture phase: a field that loses the focus by the press itself would be heard there too.
  window.addEventListener("blur", press.cancel, { signal: listeners.signal });
  keepFromOthers(container, { isActive: press.isActive, isClickOurs: () => isClickOurs, until: listeners.signal });
  return {
    cancel: press.cancel,
    dispose() {
      press.cancel();
      listeners.abort();
    },
  };
}

interface Active {
  readonly hold: Hold;
  readonly pointerId: number;
  readonly x: number;
  readonly y: number;
  readonly hasMoved: boolean;
}

interface Press extends Pick<Gesture, "cancel"> {
  isActive(): boolean;
  /** Whether this press has taken hold of something. */
  start(event: PointerEvent): boolean;
  move(event: PointerEvent): void;
  end(event: PointerEvent): void;
}

const isStart = (event: PointerEvent): boolean =>
  // On a Mac the control key makes it the second button.
  event.button === 0 && !event.ctrlKey && event.isPrimary;

function isPull({ clientX, clientY, pointerType }: PointerEvent, { x, y }: Active): boolean {
  const { slack, slope } = pointerType === "mouse" ? MOUSE : FINGER;
  const rise = Math.abs(clientY - y);
  return rise >= slack && rise >= Math.abs(clientX - x) * slope;
}

/** One press at a time: the pointer that has taken hold of something is the only one that moves it. */
function createPress(grab: GestureOptions["grab"]): Press {
  let active: Active | null = null;
  const finish = (isDrop: boolean): boolean => {
    if (active === null) return false;
    const { hold, hasMoved } = active;
    active = null;
    if (isDrop && hasMoved) hold.drop();
    else hold.cancel();
    return true;
  };
  return {
    isActive: () => active !== null,
    cancel: () => finish(false),
    start(event) {
      const hold = active === null && isStart(event) ? grab(event) : null;
      if (hold === null) return false;
      active = { hold, pointerId: event.pointerId, x: event.clientX, y: event.clientY, hasMoved: false };
      return true;
    },
    move(event) {
      if (event.pointerId !== active?.pointerId) return;
      if (event.pointerType === "mouse" && (event.buttons & LEFT) === 0) {
        finish(false); // nobody has told of the release
        return;
      }
      if (!active.hasMoved && !isPull(event, active)) return;
      active = { ...active, hasMoved: true };
      active.hold.move(event.clientY - active.y);
    },
    end(event) {
      if (event.pointerId === active?.pointerId) finish(event.type === "pointerup");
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
