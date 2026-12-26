/** The time until the running bar closes, as it stands under the last price. It is the clock of the panel, so they never disagree. */

import { computed, type ReadonlySignal } from "@preact/signals";
import { live } from "../data/live.ts";
import { clockText } from "../format.ts";
import { market, status } from "../state.ts";
import { theme } from "../theme.ts";
import { clockFace } from "../ui/bar_clock.ts";
import { serverSecond } from "../ui/second.ts";

export interface Countdown {
  readonly text: string;
  readonly colour: string;
}

const COLOURS = { calm: theme.ink, soon: theme.warn, last: theme.alarm } as const;

/** Null while no bar is running. */
export const countdown: ReadonlySignal<Countdown | null> = computed(() => {
  const symbol = market.value?.symbol;
  const hours = symbol === undefined ? undefined : status.value?.markets[symbol];
  const face = clockFace(serverSecond.value, hours, live.sessions.value);
  if (face === null || face.phase === "closed") return null;
  return { text: clockText(face.left), colour: COLOURS[face.phase] };
});
