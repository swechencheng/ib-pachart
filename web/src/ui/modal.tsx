import type { ComponentChildren, JSX } from "preact";
import { useLayoutEffect, useRef } from "preact/hooks";
import { coverPlace, isAimed } from "./aim.ts";

interface Props {
  readonly class: string;
  readonly labelledBy: string;
  /** Escape, the back gesture of a phone or a click beside the box. */
  readonly onClose: () => void;
  readonly children: ComponentChildren;
}

/** A box above the page that has to be dealt with first. The browser keeps the focus in it and gives it back afterwards. */
export function Modal({ labelledBy, onClose, children, ...rest }: Props): JSX.Element {
  const box = useRef<HTMLDialogElement>(null);
  const isGone = useRef(false);
  /** Who slips off a key and lets go outside has not chosen to leave. */
  const hasBegunBeside = useRef(false);
  const since = useRef(0);
  useLayoutEffect(() => {
    const dialog = box.current;
    dialog?.showModal();
    since.current = performance.now();
    return () => {
      isGone.current = true; // closing it is reported later, when another box may be open
      dialog?.close();
      coverPlace(new DOMRect(0, 0, window.innerWidth, window.innerHeight));
    };
  }, []);
  return (
    <dialog
      {...rest}
      ref={box}
      aria-labelledby={labelledBy}
      onClose={() => {
        if (!isGone.current) onClose();
      }}
      onClickCapture={(event) => {
        if (!isAimed(event, since.current)) event.stopPropagation();
      }}
      onPointerDown={(event) => {
        hasBegunBeside.current = isBeside(event.currentTarget, event);
      }}
      onClick={(event) => {
        if (hasBegunBeside.current && isBeside(event.currentTarget, event)) onClose();
      }}
    >
      {children}
    </dialog>
  );
}

/** The backdrop belongs to the dialog, only the place tells them apart. A key that is pressed by keyboard has no place. */
function isBeside(box: HTMLElement, { target, clientX, clientY }: MouseEvent): boolean {
  if (target !== box) return false;
  const { left, right, top, bottom } = box.getBoundingClientRect();
  return clientX < left || clientX > right || clientY < top || clientY > bottom;
}
