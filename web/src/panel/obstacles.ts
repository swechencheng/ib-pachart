/** Why a key that changes orders or the position is off, as a sentence; empty when it is on. */

import { computed } from "@preact/signals";
import { sentence } from "./names.ts";
import { painted } from "./painted.ts";
import { isClosing } from "./shown_contract.ts";

export const CLOSING = "The position is being closed.";

/** What only the desk has to know works without the broker. */
export const serverObstacle = computed<string>(() => (painted.isConnected.value ? "" : painted.obstacle.value));

/** Whatever takes risk away needs only the connection. Neither a closed market nor the limits of the day are in its way. */
export const linkObstacle = computed<string>(() => (painted.isReady.value ? "" : painted.obstacle.value));

/** The limits of the day. They bar new trades and nothing else. */
export const dayObstacle = computed<string>(() => {
  const blocked = painted.trade.value?.day.blocked ?? "";
  return painted.obstacle.value === blocked ? sentence(blocked) : "";
});

/** Whatever is to be filled now needs an open market too. */
export const marketObstacle = computed<string>(() => (dayObstacle.value === "" ? painted.obstacle.value : ""));

export const positionObstacle = computed<string>(() => linkObstacle.value || (isClosing.value ? CLOSING : ""));
