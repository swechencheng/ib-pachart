/** A hand that presses and pulls like a browser reports it: pointer events first, then those of the mouse or the finger. */

interface HandOptions {
  readonly pointerType?: "mouse" | "touch" | "pen";
  readonly pointerId?: number;
  readonly isPrimary?: boolean;
  readonly button?: number;
  readonly ctrlKey?: boolean;
}

export interface Hand {
  down(target: Element, x: number, y: number): void;
  /** `target` is what lies below the pointer; without it nothing special does. */
  move(x: number, y: number, target?: Element): void;
  up(target?: Element): void;
  /** The browser takes the pointer away, for example to scroll. */
  lose(): void;
}

export function createHand({ pointerType = "mouse", pointerId = 1, isPrimary = true, button = 0, ctrlKey = false }: HandOptions = {}): Hand {
  let [x, y, buttons] = [0, 0, 0];
  let pressed: Element | null = null;
  const send = (type: string, target: EventTarget): void => {
    const place = { bubbles: true, cancelable: true, clientX: x, clientY: y, button, buttons, ctrlKey };
    target.dispatchEvent(new PointerEvent(type, { ...place, pointerId, pointerType, isPrimary }));
  };
  const sendPlain = (type: string, target: EventTarget): void => {
    target.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: y, button, buttons, detail: 1 }));
  };
  const isMouse = pointerType === "mouse";
  return {
    down(target, downX, downY) {
      [x, y, buttons, pressed] = [downX, downY, 1, target];
      send("pointerdown", target);
      sendPlain(isMouse ? "mousedown" : "touchstart", target);
    },
    move(toX, toY, target = document.body) {
      [x, y] = [toX, toY];
      send("pointermove", target);
      sendPlain(isMouse ? "mousemove" : "touchmove", target);
    },
    up(target = pressed ?? document.body) {
      buttons = 0;
      send("pointerup", target);
      sendPlain(isMouse ? "mouseup" : "touchend", target);
      if (target === pressed) sendPlain("click", target);
      pressed = null;
    },
    lose() {
      buttons = 0;
      send("pointercancel", pressed ?? document.body);
      pressed = null;
    },
  };
}
