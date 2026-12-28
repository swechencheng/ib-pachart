/** Why a key that changes orders or the position is off, as a sentence; empty when it is on. */

import { computed } from "@preact/signals";
import { sentence } from "../format.ts";
import type { Group } from "../protocol.ts";
import { restObjection } from "../trade/closing.ts";
import { isInDoubt } from "../trade/exits.ts";
import { painted } from "./painted.ts";
import { shownGroups } from "./shown_contract.ts";

/** What only the desk has to know works without the broker. */
export const serverObstacle = computed<string>(() => (painted.isConnected.value ? "" : painted.linkObstacle.value));

/** Whatever takes risk away needs only the connection. Neither a closed market nor the limits of the day are in its way. */
export const linkObstacle = painted.linkObstacle;

export const positionObstacle = computed<string>(() => linkObstacle.value || closeObstacle(shownGroups.value));

/** Why these trades cannot be closed. */
export function closeObstacle(groups: readonly Group[]): string {
  return lostObstacle(groups) || restObjection(groups);
}

/** The desk closes nothing while one of the orders is lost. */
export function lostObstacle(groups: readonly Group[]): string {
  const isWaiting = groups.some((group) => (group.isClosing || group.isShrinking) && isInDoubt(group));
  return isWaiting ? "The close waits for a lost order." : "";
}

/** The desk writes its reasons for the middle of a line. */
export const newTradeObstacle = computed<string>(() => sentence(painted.obstacle.value));

/** Only a limit of the day keeps new trades away. */
export const isDayOver = computed(() => painted.obstacle.value !== "" && painted.obstacle.value === painted.trade.value?.day.blocked);
