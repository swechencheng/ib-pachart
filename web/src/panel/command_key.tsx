/** A key that sends a command and is no entry: closing, cancelling, answering a warning. */

import { computed, type ReadonlySignal } from "@preact/signals";
import type { ComponentChildren, JSX } from "preact";
import type { Preview } from "../state.ts";
import { useAsSignal } from "./as_signal.ts";
import { useFresh } from "./fresh.ts";
import { painted } from "./painted.ts";
import { usePointing } from "./pointing.ts";
import { type ReadDeed, usePress } from "./press.ts";

/** The other account can have the same warning and the same orders. With the same words the key means those then. */
const account = computed(() => painted.trade.value?.account);

interface CommandKeyProps {
  /** Why the key is off, as a sentence; empty when it is on. */
  readonly obstacle: string;
  /** What a press does by what is painted now. It is only asked while the key is on. */
  readonly read: ReadDeed;
  readonly class?: string;
  readonly isMain?: boolean;
  /** For one choice out of a few: whether it is the one that counts now. */
  readonly isChosen?: boolean;
  /** Its name for a screen reader when the text alone does not say enough. */
  readonly label?: string;
  /** What the text cannot say, shown while the pointer rests on the key. */
  readonly hint?: string;
  /** When this changes, the key does something else than a moment ago and does not take a press that was meant for it. */
  readonly meaning?: string;
  /** The trade it opens, for the chart while the pointer rests on the key. */
  readonly preview?: ReadonlySignal<Preview | null>;
  readonly children: ComponentChildren;
}

export function CommandKey(props: CommandKeyProps): JSX.Element {
  const { obstacle, read, isChosen, label, hint = "", meaning = "", children } = props;
  const isFresh = useFresh(useAsSignal(`${account.value} ${meaning}`));
  const { forget, handlers: pointing } = usePointing(props.preview ?? null);
  const { isWaiting, handlers: press } = usePress(() => {
    const deed = obstacle !== "" || isFresh.peek() ? null : read();
    if (deed === null) return null;
    return () => {
      forget();
      return deed();
    };
  });
  return (
    <button
      type="button"
      class={props.class ?? "plain-key"}
      data-weight={props.isMain === true ? "main" : undefined}
      aria-label={label}
      aria-pressed={isChosen}
      aria-busy={isWaiting}
      disabled={obstacle !== ""}
      title={obstacle || hint}
      {...pointing}
      {...press}
    >
      {children}
    </button>
  );
}
