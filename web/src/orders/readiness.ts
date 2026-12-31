/** Whether the page can change orders, and why it cannot: sentences that are empty when it can. */

import { computed } from "@preact/signals";
import { activeTool, connection, isPanelShown, market, pad, status, trade } from "../state.ts";
import { serverSecond } from "../ui/second.ts";

/** Why nothing can be changed at all. */
export const linkObstacle = computed<string>(() => {
  if (connection.value !== "live") return "Not connected to the server.";
  return trade.value?.link === "ready" ? "" : "Orders are not connected.";
});

/** Lines can be moved and cancelled. */
export const isReady = computed(() => linkObstacle.value === "");

/**
 * Whether a press on the chart can mean an order. With a drawing tool in the hand it draws. A phone only shows the orders
 * until its panel is open: it is carried around and scrolled with a thumb.
 */
export const isInReach = computed(() => activeTool.value === null && isPanelShown.value);

/** Why no order can be sent that only ends the position. */
export const exitObstacle = computed<string>(() => {
  const hours = status.value?.markets[market.value?.symbol ?? ""];
  if (linkObstacle.value !== "") return linkObstacle.value;
  if (hours?.isOpen === false) return "The market is closed.";
  return hours?.isStale === true ? "There are no new prices." : "";
});

/** Shortly before a break the desk closes what is open, unless the trader keeps it. It begins nothing new then. */
const isEnding = computed(() => {
  const flatten = trade.value?.flatten ?? null;
  return flatten !== null && !flatten.isKept && serverSecond.value >= flatten.at;
});

/** The gateway of the prices can be away while the one of the orders is there. */
const feedObstacle = computed(() => ((status.value?.feed ?? "ready") === "ready" ? "" : "There are no live prices."));

/** Why no entry can be sent. The limits of the day bar new trades, never the way out. */
export const obstacle = computed<string>(() => {
  const blocked = trade.value?.day.blocked ?? "";
  const why = exitObstacle.value || feedObstacle.value || blocked || (isEnding.value ? "No new trades right before the break." : "");
  // The server takes the stop of every entry from the bars.
  return why || (pad.value === null ? "There is no finished bar yet." : "");
});
