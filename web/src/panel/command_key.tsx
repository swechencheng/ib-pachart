/** A key that sends a command and is no entry: closing, cancelling, answering an alert. */

import { type ReadonlySignal, signal, useComputed } from "@preact/signals";
import type { ComponentChildren, JSX } from "preact";
import { useFresh } from "./fresh.ts";
import { type ReadDeed, usePress } from "./press.ts";

export interface CommandKeyProps {
  /** Why the key is off, as a sentence; empty when it is on. */
  readonly obstacle: ReadonlySignal<string>;
  /** What a press does by what is painted now. It is only asked while the key is on. */
  readonly read: ReadDeed;
  readonly class?: string;
  readonly isMain?: boolean;
  /** For one choice out of a few: whether it is the one that counts now. */
  readonly isChosen?: ReadonlySignal<boolean>;
  /** Its name for a screen reader when the text alone does not say enough. */
  readonly label?: string | ReadonlySignal<string>;
  /** What the text cannot say, shown while the pointer rests on the key. */
  readonly hint?: string | ReadonlySignal<string>;
  /** When this changes, the key does something else than a moment ago and does not take a press that was meant for it. */
  readonly meaning?: ReadonlySignal<string>;
  readonly children: ComponentChildren;
}

const ALWAYS_THE_SAME = signal("");

export function CommandKey(props: CommandKeyProps): JSX.Element {
  const { obstacle, read, isChosen, label, hint = "", meaning = ALWAYS_THE_SAME, children } = props;
  const isOff = useComputed(() => obstacle.value !== "");
  const title = useComputed(() => obstacle.value || (typeof hint === "string" ? hint : hint.value));
  const isFresh = useFresh(meaning);
  const { isWaiting, handlers } = usePress(() => (isOff.peek() || isFresh.peek() ? null : read()));
  return (
    <button
      type="button"
      class={props.class ?? "plain-key"}
      data-weight={props.isMain === true ? "main" : undefined}
      aria-label={label}
      aria-pressed={isChosen}
      aria-busy={isWaiting}
      disabled={isOff}
      title={title}
      {...handlers}
    >
      {children}
    </button>
  );
}
