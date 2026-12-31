/**
 * The whole page with a made-up market. The address chooses what is wrong or special, for example
 * `/dev/shell.html?desk=long and waiting&real&other&roll=waiting&start=73200`. `start` is the time in seconds after the
 * open of the session, `desk` one of the scenes in panel_scenes.ts.
 */

import "../src/styles/tokens.css";
import "../src/styles/base.css";
import "../src/styles/shell.css";
import "../src/styles/chart.css";
import "../src/styles/panel.css";
import { batch } from "@preact/signals";
import { render } from "preact";
import { createFiveMinuteChart } from "../src/chart/five.ts";
import { createSideChart } from "../src/chart/side.ts";
import { live } from "../src/data/live.ts";
import { listenToKeys } from "../src/keys.ts";
import { server } from "../src/net/api.ts";
import * as line from "../src/net/line.ts";
import { attachOrders } from "../src/orders/attach.ts";
import { TradingPanel } from "../src/panel/panel.tsx";
import { TradeBar } from "../src/panel/trade_bar.tsx";
import type { MarketStatus, Status, Trade } from "../src/protocol.ts";
import * as state from "../src/state.ts";
import { followWindow } from "../src/ui/layout.ts";
import type { ShellParts } from "../src/ui/parts.ts";
import { Shell } from "../src/ui/shell.tsx";
import { followTitle } from "../src/ui/title.ts";
import { serveDrawings } from "./draw_server.ts";
import { SCENES as DESKS } from "./panel_scenes.ts";
import { startWorld } from "./world.ts";

const wanted = new URLSearchParams(location.search);
const HOUR = 3600;

const parts: ShellParts = {
  createFiveMinuteChart,
  createSideChart,
  attachOrders,
  loadDrawings: () => import("../src/draw/attach.ts"),
  TradingPanel,
  TradeBar,
};

startWorld({
  start: Number(wanted.get("start") ?? (wanted.has("closed") ? 23.2 * HOUR : 20.4 * HOUR)),
  ticksPerSecond: Number(wanted.get("speed") ?? 12),
  canTrade: !wanted.has("view"),
});

const setTrade = (change: Partial<Trade>): void => {
  if (state.trade.value !== null) state.trade.value = { ...state.trade.value, ...change };
};
const setStatus = (change: Partial<Status>): void => {
  if (state.status.value !== null) state.status.value = { ...state.status.value, ...change };
};
const setMarket = (change: Partial<MarketStatus>): void => {
  const until = server().nowMs() / 1000 + HOUR;
  setStatus({ markets: { MES: { isOpen: true, isStale: false, until, ...change } } });
};
const setRoll = (roll: "planned" | "waiting"): void => {
  const { value } = state.market;
  if (value !== null) state.market.value = { ...value, roll: { date: "2027-03-15", next: "MESM7", state: roll } };
};
const ask = (isHeld: boolean): void => {
  void state.askTrader({
    title: isHeld ? "Trade the real account?" : "Move the stop further away?",
    text: isHeld
      ? "From now on every order is sent with real money. Open trades on the paper account stay managed."
      : "From 6904.25 to 6901.75. That risks $12.50 more.",
    yes: isHeld ? "Hold to use the real account" : "Move the stop",
    isHeld,
  });
};

const SCENES: Readonly<Record<string, (value: string) => void>> = {
  desk: (value) => DESKS[value]?.(),
  real: () => setTrade({ account: "real" }),
  other: () => setTrade({ other: { account: "real", text: "MES +1, 2 orders", isBad: false } }),
  unlinked: () => setTrade({ link: "down", reason: "no gateway on port 4002" }),
  gateway: () => setStatus({ feed: "down", reason: "no gateway on port 4001" }),
  closed: () => setMarket({ isOpen: false, until: Math.ceil(server().nowMs() / 1000 / HOUR) * HOUR }),
  stale: () => setMarket({ isStale: true }),
  lost: () => {
    line.isGreeted.value = false;
    state.connection.value = "lost";
  },
  roll: (value) => setRoll(value === "waiting" ? "waiting" : "planned"),
  ask: () => ask(false),
  hold: () => ask(true),
  toasts: () => {
    state.notify("good", "Bought 1 MES at 6908.25");
    state.notify("info", "The stop follows the swings now");
    state.notify("warn", "The price has changed. Nothing was sent.");
    state.notify("bad", "The broker refused the order: the price does not fit the minimum variation of this contract.");
  },
};

line.isGreeted.value = true;
line.lastHeardMs.value = server().nowMs();
line.lastPriceMs.value = server().nowMs();
batch(() => {
  for (const [name, play] of Object.entries(SCENES)) {
    const value = wanted.get(name);
    if (value !== null) play(value);
  }
});

serveDrawings("202703");
followWindow();
followTitle();
listenToKeys(window);
const root = document.getElementById("page");
if (root !== null) render(<Shell parts={parts} />, root);
// For the scripts that take pictures and measure.
Object.assign(window, { __pachart: { live, state, line } });
