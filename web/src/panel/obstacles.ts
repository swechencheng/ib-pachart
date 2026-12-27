/** Why a key that changes orders or the position is off, as a sentence; empty when it is on. */

import { computed } from "@preact/signals";
import { CLOSING } from "../orders/objection.ts";
import type { Group } from "../protocol.ts";
import { isInDoubt } from "../trade/exits.ts";
import { sentence } from "./names.ts";
import { painted } from "./painted.ts";
import { shownGroups } from "./shown_contract.ts";

/** What only the desk has to know works without the broker. */
export const serverObstacle = computed<string>(() => (painted.isConnected.value ? "" : painted.linkObstacle.value));

/** Whatever takes risk away needs only the connection. Neither a closed market nor the limits of the day are in its way. */
export const linkObstacle = painted.linkObstacle;

export const positionObstacle = computed<string>(() => linkObstacle.value || closingObstacle(shownGroups.value));

/** Nothing can be done with trades that are being closed, and the desk closes none while one of its orders is lost. */
export function closingObstacle(groups: readonly Group[]): string {
  const closing = groups.filter((group) => group.isClosing);
  if (closing.length === 0) return "";
  return closing.some(isInDoubt) ? "The close waits for a lost order." : CLOSING;
}

/** The desk writes its reasons for the middle of a line. */
export const newTradeObstacle = computed<string>(() => sentence(painted.obstacle.value));

/** Only a limit of the day keeps new trades away. */
export const isDayOver = computed(() => painted.obstacle.value !== "" && painted.obstacle.value === painted.trade.value?.day.blocked);
