/** Why a key that changes orders or the position is off, as a sentence; empty when it is on. */

import { computed } from "@preact/signals";
import { painted } from "./painted.ts";
import { isClosing } from "./shown_contract.ts";

export const CLOSING = "The position is being closed.";

/** Whatever takes risk away needs only the connection. Neither a closed market nor the limits of the day are in its way. */
export const linkObstacle = computed<string>(() => (painted.isReady.value ? "" : painted.obstacle.value));

export const positionObstacle = computed<string>(() => linkObstacle.value || (isClosing.value ? CLOSING : ""));
