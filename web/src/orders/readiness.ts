/** Whether the page can change orders, and why it cannot send a new one. */

import { computed } from "@preact/signals";
import { connection, market, pad, status, trade } from "../state.ts";

/** Lines can be moved and cancelled. */
export const isReady = computed(() => connection.value === "live" && trade.value?.link === "ready");

/** Why no entry can be sent now, as a sentence; empty when one can. */
export const obstacle = computed<string>(() => {
  if (connection.value !== "live") return "Not connected to the server.";
  if (trade.value?.link !== "ready") return "Orders are not connected.";
  const hours = status.value?.markets[market.value?.symbol ?? ""];
  if (hours?.isOpen === false) return "The market is closed.";
  if (hours?.isStale === true) return "There are no new prices.";
  if (trade.value.day.blocked !== "") return trade.value.day.blocked;
  // The server takes the stop of every entry from the finished bars.
  return pad.value === null ? "There is no finished bar yet." : "";
});
