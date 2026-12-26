/** A press on a key that sends something: it does what the key said when it went down, and it does it once. */

import { type ReadonlySignal, signal } from "@preact/signals";
import { useMemo, useRef } from "preact/hooks";
import type { AccountKind } from "../protocol.ts";
import { notify, trade } from "../state.ts";
import { painted } from "./painted.ts";
import { isSteady } from "./steady.ts";

/** Sends what the trader wants. */
export type Deed = () => Promise<unknown>;

/** What a press does by what the key shows at this moment; null while the key is off. */
export type ReadDeed = () => Deed | null;

export interface Press {
  /** The answer is late enough to show it. */
  readonly isWaiting: ReadonlySignal<boolean>;
  readonly handlers: {
    readonly onPointerDown: (event: PointerEvent) => void;
    readonly onMouseDown: (event: MouseEvent) => void;
    readonly onKeyDown: (event: KeyboardEvent) => void;
    readonly onClick: (event: MouseEvent) => void;
  };
}

/** What the key said when it went down. */
interface Picture {
  readonly isByPointer: boolean;
  readonly deed: Deed | null;
  readonly account: AccountKind | undefined;
}

const SIGN_MS = 150;
/** The second press of a double click never counts, however fast the answer to the first one was. */
const DOUBLE_CLICK_MS = 500;
const PATIENCE_MS = 2000;

export function usePress(read: ReadDeed): Press {
  const newest = useRef(read);
  newest.current = read;
  return useMemo(() => createPress(() => newest.current()), []);
}

export function createPress(read: ReadDeed): Press {
  const { isWaiting, run } = createOnce();
  let picture: Picture | null = null;

  const take = (isByPointer: boolean): Picture => ({ isByPointer, deed: read(), account: painted.trade.peek()?.account });
  const act = ({ deed, account }: Picture): void => {
    if (deed === null) return;
    if (trade.peek()?.account === account) run(deed);
    else notify("warn", "The account has changed. Nothing was sent.");
  };

  return {
    isWaiting,
    handlers: {
      onPointerDown(event) {
        picture = event.button === 0 && isSteady(event.currentTarget) ? take(true) : null;
      },
      // A key that took the focus would be pressed again by the next space.
      onMouseDown: (event) => event.preventDefault(),
      onKeyDown(event) {
        if (event.key !== "Enter" && event.key !== " ") return;
        if (event.repeat) event.preventDefault();
        else picture = take(false);
      },
      onClick(event) {
        // A keyboard and a screen reader click without a pointer.
        const isByPointer = event.detail > 0;
        const known = picture?.isByPointer === isByPointer ? picture : null;
        picture = null;
        if (known !== null) act(known);
        else if (!isByPointer) act(take(false));
      },
    },
  };
}

/** Runs one deed at a time; what comes in between is dropped. */
function createOnce(): { readonly isWaiting: ReadonlySignal<boolean>; readonly run: (deed: Deed) => void } {
  const isWaiting = signal(false);
  /** The press that is still on its way. After its patience has run out it may be an older one that comes to an end. */
  let current: symbol | null = null;

  const answered = (own: symbol): void => {
    if (current === own) isWaiting.value = false;
  };
  const free = (own: symbol): void => {
    answered(own);
    if (current === own) current = null;
  };
  const run = async (deed: Deed): Promise<void> => {
    if (current !== null) return;
    const own = Symbol("press");
    current = own;
    const sign = setTimeout(() => (isWaiting.value = true), SIGN_MS);
    setTimeout(() => free(own), PATIENCE_MS);
    const pause = new Promise((resolve) => setTimeout(resolve, DOUBLE_CLICK_MS));
    try {
      await deed();
    } catch (error) {
      console.error("a command from the panel failed", error);
    }
    clearTimeout(sign);
    answered(own);
    await pause;
    free(own);
  };
  return { isWaiting, run: (deed) => void run(deed) };
}
