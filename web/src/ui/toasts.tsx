import type { JSX } from "preact";
import type { NoteLevel } from "../protocol.ts";
import { dismissToast, toasts } from "../state.ts";

/** Whether a screen reader interrupts itself for the message. */
const ROLES: Readonly<Record<NoteLevel, "status" | "alert">> = { info: "status", good: "status", warn: "alert", bad: "alert" };

/** What has just happened, the newest at the bottom. A click takes a message away. */
export function Toasts(): JSX.Element {
  return (
    <div class="toasts">
      {toasts.value.map(({ id, level, text }) => (
        <div key={id} role={ROLES[level]}>
          <button type="button" class="toast" data-level={level} title="Dismiss" onClick={() => dismissToast(id)}>
            {text}
          </button>
        </div>
      ))}
    </div>
  );
}
