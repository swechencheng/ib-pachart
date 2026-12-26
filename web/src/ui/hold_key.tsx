import { useSignal, useSignalEffect } from "@preact/signals";
import type { JSX } from "preact";

/** The style sheet fills the key in the same time. */
const HOLD_MS = 1000;

interface Props {
  readonly text: string;
  readonly onHeld: () => void;
}

/** A key for what must not happen by accident: only holding it for a second, with the pointer or the space bar, counts. */
export function HoldKey({ text, onHeld }: Props): JSX.Element {
  const isHeld = useSignal(false);
  useSignalEffect(() => {
    if (!isHeld.value) return;
    const timer = setTimeout(() => {
      isHeld.value = false;
      onHeld();
    }, HOLD_MS);
    return () => clearTimeout(timer);
  });
  const letGo = (): void => {
    isHeld.value = false;
  };
  return (
    <button
      type="button"
      class="hold-key"
      data-held={isHeld.value}
      onPointerDown={(event) => {
        letSlideOff(event);
        if (event.button === 0) isHeld.value = true;
      }}
      onPointerUp={letGo}
      onPointerLeave={letGo}
      onPointerCancel={letGo}
      onBlur={letGo}
      onContextMenu={(event) => event.preventDefault()}
      onKeyDown={(event) => {
        if (event.key !== " ") return;
        event.preventDefault();
        if (!event.repeat) isHeld.value = true;
      }}
      onKeyUp={letGo}
    >
      <span>{text}</span>
    </button>
  );
}

/** A touch belongs to the element it began on, here the text of the key, and then nobody notices that it has left. */
function letSlideOff({ target, pointerId }: PointerEvent): void {
  if (target instanceof Element && target.hasPointerCapture(pointerId)) target.releasePointerCapture(pointerId);
}
