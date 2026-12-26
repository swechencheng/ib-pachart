/** Whether what is on the screen can be trusted, in a few words. When several things are wrong, the first cause counts. */

import { computed } from "@preact/signals";
import { isGreeted, isMisfit } from "../net/line.ts";
import type { LinkState } from "../protocol.ts";
import { canTrade, connection, market, status, trade } from "../state.ts";

export interface LinkInfo {
  /** `closed`: nothing is wrong, but nothing happens either. */
  readonly state: LinkState | "closed";
  readonly text: string;
  /** The same for a header without room. */
  readonly short: string;
  /** Why, as a sentence. Empty when there is nothing to add. */
  readonly reason: string;
}

const SHORT: Readonly<Record<string, string>> = {
  "Wrong version": "Old page",
  "Not connected": "Offline",
  "Gateway not connected": "No gateway",
  "IBKR not connected": "No IBKR",
  "Orders not connected": "Orders off",
  "Market closed": "Closed",
  "No new prices": "No prices",
};

const info = (state: LinkInfo["state"], text: string, reason = ""): LinkInfo => ({
  state,
  text,
  short: SHORT[text] ?? text,
  reason,
});

const LIVE = info("ready", "Live");
const LOADING = info("connecting", "Loading");

export const linkInfo = computed<LinkInfo>(() => ownLine() ?? gateway() ?? chart() ?? orders() ?? prices() ?? LIVE);

/** The connection between this page and the server. */
function ownLine(): LinkInfo | null {
  if (isMisfit.value) {
    const help = "Build the page, restart the server and load this page again.";
    return info("down", "Wrong version", `This page and the server do not belong together. ${help}`);
  }
  if (isGreeted.value) return null;
  if (connection.value === "opening") return info("connecting", "Connecting", "The server has not answered yet. The page keeps trying.");
  return info("down", "Not connected", "No connection to the server. The page keeps trying.");
}

function gateway(): LinkInfo | null {
  const { feed, reason } = status.value ?? { feed: "ready", reason: "" };
  if (feed === "ready") return null;
  return info(feed, feed === "degraded" ? "IBKR not connected" : "Gateway not connected", sentence(reason));
}

function chart(): LinkInfo | null {
  return connection.value === "live" ? null : LOADING;
}

function orders(): LinkInfo | null {
  if (!canTrade.value) return null;
  if (trade.value === null) return LOADING;
  const { link, reason } = trade.value;
  return link === "ready" ? null : info(link, "Orders not connected", sentence(reason));
}

function prices(): LinkInfo | null {
  const symbol = market.value?.symbol;
  const shown = symbol === undefined ? undefined : status.value?.markets[symbol];
  if (shown?.isOpen === false) return info("closed", "Market closed");
  if (shown?.isStale === true) {
    return info("degraded", "No new prices", "The market is open, but no price has come for a while.");
  }
  const remark = status.value?.reason ?? "";
  return remark === "" ? null : info("degraded", LIVE.text, sentence(remark));
}

/** The reasons of the server are written to follow a colon: "no gateway on port 4001". */
function sentence(reason: string): string {
  if (reason === "") return "";
  const start = reason.slice(0, 1).toUpperCase() + reason.slice(1);
  return /[.?!]$/.test(start) ? start : `${start}.`;
}
