import type { JSX } from "preact";
import { useLayoutEffect, useRef } from "preact/hooks";
import { sentence } from "../format.ts";
import type { NoteLevel } from "../protocol.ts";
import { dismissToast, type Toast, toasts } from "../state.ts";
import { coverPlace, isAimed } from "./aim.ts";

/** Whether a screen reader interrupts itself for the message. */
const ROLES: Readonly<Record<NoteLevel, "status" | "alert">> = { info: "status", good: "status", warn: "alert", bad: "alert" };

/** What has just happened, the newest at the bottom. A click takes a message away. */
export function Toasts(): JSX.Element {
  return (
    <div class="toasts">
      {toasts.value.map((toast) => (
        <Message key={toast.id} {...toast} />
      ))}
    </div>
  );
}

function Message({ id, level, text }: Toast): JSX.Element {
  const item = useRef<HTMLDivElement>(null);
  const since = useRef(0);
  useLayoutEffect(() => {
    since.current = performance.now();
    const stack = item.current?.parentElement;
    return () => {
      // The others move into the gap, so the whole stack is a place where a press may go wrong.
      if (stack) coverPlace(stack.getBoundingClientRect());
    };
  }, []);
  return (
    <div role={ROLES[level]} ref={item}>
      <button
        type="button"
        class="toast"
        data-level={level}
        title="Dismiss"
        onClick={(event) => {
          if (isAimed(event, since.current)) dismissToast(id);
        }}
      >
        {sentence(text)}
      </button>
    </div>
  );
}
