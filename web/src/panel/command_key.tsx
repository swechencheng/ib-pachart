/** A key that sends a command and is no entry: closing, cancelling, answering an alert. */

import { type ReadonlySignal, useComputed } from "@preact/signals";
import type { ComponentChildren, JSX } from "preact";
import { type ReadDeed, usePress } from "./press.ts";

export interface CommandKeyProps {
  /** Why the key is off, as a sentence; empty when it is on. */
  readonly obstacle: ReadonlySignal<string>;
  /** What a press does by what is painted now. It is only asked while the key is on. */
  readonly read: ReadDeed;
  readonly class?: string;
  readonly isMain?: boolean;
  /** For a switch: whether it is the one that counts now. */
  readonly isChosen?: ReadonlySignal<boolean>;
  /** Its name for a screen reader when the text alone does not say enough. */
  readonly label?: string | ReadonlySignal<string>;
  readonly children: ComponentChildren;
}

export function CommandKey(props: CommandKeyProps): JSX.Element {
  const { obstacle, read, isChosen, label, children } = props;
  const isOff = useComputed(() => obstacle.value !== "");
  const { isWaiting, handlers } = usePress(() => (obstacle.peek() === "" ? read() : null));
  return (
    <button
      type="button"
      class={props.class ?? "plain-key"}
      data-weight={props.isMain === true ? "main" : undefined}
      aria-label={label}
      aria-pressed={isChosen}
      aria-busy={isWaiting}
      disabled={isOff}
      title={obstacle}
      {...handlers}
    >
      {children}
    </button>
  );
}
