// @vitest-environment happy-dom
import { beforeEach, expect, test } from "vitest";
import { isGreeted, isMisfit } from "../../src/net/line.ts";
import type { LinkState, MarketStatus, Trade } from "../../src/protocol.ts";
import { connection, hello, status, trade } from "../../src/state.ts";
import { linkInfo } from "../../src/ui/link_state.ts";
import { EMPTY_TRADE, openPage } from "../fake_page.ts";

beforeEach(() => {
  openPage();
  isMisfit.value = false;
  isGreeted.value = true;
  feed("ready");
});

const OPEN: MarketStatus = { isOpen: true, until: 2_000_000_000, isStale: false };

function feed(state: LinkState, reason = "", mes: MarketStatus = OPEN): void {
  status.value = { t: "status", feed: state, reason, markets: { MES: mes } };
}
function desk(change: Partial<Trade>): void {
  trade.value = { ...EMPTY_TRADE, ...change };
}
const seen = (): readonly [string, string, string] => [linkInfo.value.state, linkInfo.value.text, linkInfo.value.reason];

test("every state has a word for a header without room, and none is longer than the text", () => {
  const states: (() => void)[] = [
    () => feed("ready"),
    () => feed("down"),
    () => feed("degraded"),
    () => desk({ link: "down" }),
    () => feed("ready", "", { ...OPEN, isOpen: false }),
    () => feed("ready", "", { ...OPEN, isStale: true }),
    () => (isGreeted.value = false),
    () => (connection.value = "lost"),
    () => (connection.value = "opening"),
    () => (isMisfit.value = true),
  ];
  for (const change of states) {
    change();
    const { text, short } = linkInfo.value;
    expect(short).not.toBe("");
    expect(short.length).toBeLessThanOrEqual(Math.min(text.length, 10));
  }
});

test("all is well", () => {
  expect(seen()).toEqual(["ready", "Live", ""]);
});

test("before the first word of the server the page is connecting", () => {
  connection.value = "opening";
  isGreeted.value = false;

  expect(seen()).toEqual(["connecting", "Connecting", "The server has not answered yet. The page keeps trying."]);
});

test("a connection that broke", () => {
  connection.value = "lost";
  isGreeted.value = false;
  feed("down", "the gateway does not answer");

  expect(seen()).toEqual(["down", "Not connected", "No connection to the server. The page keeps trying."]);
});

test("connected again, the chart is still on its way", () => {
  connection.value = "lost";

  expect(seen()).toEqual(["connecting", "Loading", ""]);
});

test.each([
  ["connecting", "connecting"],
  ["down", "down"],
] as const)("the gateway is %s: that is why nothing comes", (state, color) => {
  feed(state, "no gateway on port 4001");
  connection.value = "opening";

  expect(seen()).toEqual([color, "Gateway not connected", "No gateway on port 4001."]);
});

test("the gateway is there, but it has lost IBKR", () => {
  feed("degraded", "the gateway has lost IBKR");

  expect(seen()).toEqual(["degraded", "IBKR not connected", "The gateway has lost IBKR."]);
});

test.each([
  ["connecting", "connecting"],
  ["down", "down"],
  ["degraded", "degraded"],
] as const)("the orders of a trader are %s", (state, color) => {
  desk({ link: state, reason: "client id 8772 is still in use" });

  expect(seen()).toEqual([color, "Orders not connected", "Client id 8772 is still in use."]);
});

test("the desk comes last after the chart", () => {
  trade.value = null;

  expect(seen()).toEqual(["connecting", "Loading", ""]);
});

test("who may only look on never hears of orders", () => {
  trade.value = null;
  if (hello.value !== null) hello.value = { ...hello.value, canTrade: false };

  expect(seen()).toEqual(["ready", "Live", ""]);
});

test("a closed market is no fault, but a missing connection is worth knowing then too", () => {
  const closed = { ...OPEN, isOpen: false };
  feed("ready", "", closed);
  expect(seen()).toEqual(["closed", "Market closed", ""]);

  desk({ link: "down" });
  expect(seen()).toEqual(["down", "Orders not connected", ""]);
});

test("an open market without prices", () => {
  feed("ready", "", { ...OPEN, isStale: true });

  expect(seen()).toEqual(["degraded", "No new prices", "The market is open, but no price has come for a while."]);
});

test("prices come, but the gateway has something to say", () => {
  feed("ready", "IBKR data farm down: usfarm (market data)");

  expect(seen()).toEqual(["degraded", "Live", "IBKR data farm down: usfarm (market data)."]);
});

test("no word about this market yet: nothing to worry about", () => {
  status.value = { t: "status", feed: "ready", reason: "", markets: {} };

  expect(seen()).toEqual(["ready", "Live", ""]);
});

test("a server of another version", () => {
  isMisfit.value = true;
  isGreeted.value = false;
  connection.value = "opening";

  expect(seen()).toEqual([
    "down",
    "Wrong version",
    "This page and the server do not belong together. Build the page, restart the server and load this page again.",
  ]);
});
