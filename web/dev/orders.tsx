/**
 * The orders on the chart, with a made-up market and a desk that answers a moment later. The address chooses what is
 * there at first, for example `/dev/orders.html?show=long,fills&speed=0.001&symbol=MBT`; the keys at the right do the same.
 */

import "../src/styles/tokens.css";
import "../src/styles/base.css";
import "../src/styles/shell.css";
import "../src/styles/chart.css";
import "../src/styles/panel.css";
import { batch, effect } from "@preact/signals";
import { type JSX, render } from "preact";
import { useLayoutEffect, useRef } from "preact/hooks";
import { createFiveMinuteChart } from "../src/chart/five.ts";
import { createSideChart } from "../src/chart/side.ts";
import { live } from "../src/data/live.ts";
import { BAR_SECONDS } from "../src/data/types.ts";
import { listenToKeys } from "../src/keys.ts";
import { connectServer, server } from "../src/net/api.ts";
import { attachOrders } from "../src/orders/attach.ts";
import type { Fill, Group, InstrumentInfo, Position, Side } from "../src/protocol.ts";
import * as state from "../src/state.ts";
import { QuestionDialog } from "../src/ui/question.tsx";
import { Toasts } from "../src/ui/toasts.tsx";
import { createDesk, groupOf, legOf } from "./orders_desk.ts";
import { MES, startWorld } from "./world.ts";

const wanted = new URLSearchParams(location.search);
const HOUR = 3600;
const BITCOIN: InstrumentInfo = { ...MES, symbol: "MBT", family: "MBT", tickSize: 5, decimals: 0, tickValue: 0.5 };

const speed = Number(wanted.get("speed") ?? 12);
startWorld({ start: Number(wanted.get("start") ?? 20.4 * HOUR), ticksPerSecond: speed });
const desk = createDesk(server().nowMs);
connectServer(desk.api);
listenToKeys(window);
if (wanted.get("symbol") === "MBT" && state.market.value !== null) state.market.value = { ...state.market.value, symbol: "MBT", instrument: BITCOIN };
effect(() => {
  const price = state.lastPrice.value;
  if (price !== null) setTimeout(() => desk.touch(price));
});

const now = (): number => state.lastPrice.value ?? 0;
const groups = (): readonly Group[] => state.trade.value?.groups ?? [];
const positions = (): readonly Position[] => state.trade.value?.positions ?? [];
const add = (...added: readonly Group[]): void => desk.show([...groups(), ...added], positions());
const positionAt = (quantity: number, average: number): Position => ({
  symbol: "MES",
  contractId: state.market.value?.contract.id ?? 0,
  contract: "MESH7",
  quantity,
  average,
  atBroker: null,
});

function waiting(id: string, firstId: number, side: Side, distance: number): Group {
  const entry = now() + side * distance;
  const away: Side = side === 1 ? -1 : 1;
  return groupOf(id, side, [
    legOf(firstId, "entry", side, entry),
    legOf(firstId + 1, "target", away, entry + side * 34, { status: "held" }),
    legOf(firstId + 2, "stop", away, entry - side * 17, { status: "held" }),
  ]);
}

const long = (stop = 19, target = 38): Group =>
  groupOf(
    "long",
    1,
    [
      legOf(11, "target", -1, now() + target, { quantity: 2 }),
      legOf(12, "stop", -1, now() - stop, { quantity: 2 }),
    ],
    { quantity: 2, open: 2 },
  );

function fills(): readonly Fill[] {
  const time = Math.floor(server().nowMs() / 1000);
  const fillAt = (bars: number, side: Side, values: Partial<Fill>): Fill => {
    const bar = live.store.bars.at(-1 - bars);
    const price = side === 1 ? (bar?.low ?? 0) + 2 : (bar?.high ?? 0) - 2;
    return { id: `f${bars}${side}`, symbol: "MES", contractId: 11, time: time - bars * BAR_SECONDS, side, quantity: 1, price, role: "entry", ...values };
  };
  const first = fillAt(30, 1, { quantity: 2 });
  return [
    first,
    { ...first, id: "same", time: first.time + 70 },
    fillAt(22, -1, { role: "target", quantity: 2 }),
    fillAt(14, -1, {}),
    fillAt(9, 1, { role: "stop" }),
    fillAt(4, 1, {}),
    fillAt(3, -1, { role: "stop" }),
  ];
}

const SCENES: Readonly<Record<string, () => void>> = {
  nothing: () => batch(() => (desk.show([], [], []), (state.draftPrice.value = state.draftPair.value = null))),
  waiting: () => add(waiting("w", 21, 1, 9)),
  long: () => desk.show([...groups(), long()], [positionAt(2, now() - 5)]),
  short: () => desk.show([groupOf("short", -1, [legOf(31, "target", 1, now() - 30), legOf(32, "stop", 1, now() + 16)], { open: 1 })], [positionAt(-1, now() + 4)]),
  equal: () => add(waiting("e1", 41, 1, 12), waiting("e2", 51, 1, 12), waiting("e3", 61, 1, 13), waiting("e4", 71, -1, 12)),
  far: () => desk.show([long(90, 120)], [positionAt(2, now() - 5)]),
  near: () => desk.show([long(2, 3)], [positionAt(2, now() - 1)]),
  states: () =>
    add(
      groupOf("s1", 1, [legOf(81, "entry", 1, now() + 14, { status: "sending" })]),
      groupOf("s2", 1, [legOf(82, "stop", -1, now() - 12, { status: "cancelling" })], { open: 1 }),
      groupOf("s3", 1, [legOf(83, "target", -1, now() + 26, { status: "unknown", note: "The broker does not know this order any more." })], { open: 1 }),
      groupOf("s4", 1, [legOf(84, "stop", -1, now() - 24, { status: "changing", asked: now() - 18 })], { open: 1 }),
      groupOf("s5", 1, [legOf(85, "exit", -1, now() + 34)], { open: 1 }),
      groupOf("s6", 1, [legOf(86, "entry", 1, now() + 20, { status: "pending" }), legOf(87, "stop", -1, now() + 2, { status: "held" })]),
    ),
  closing: () => {
    // As after "Close": the target goes through the market.
    const [target, stop] = long().legs;
    if (target === undefined || stop === undefined) return;
    desk.show([groupOf("long", 1, [{ ...target, asked: now() - 4, status: "changing" }, stop], { open: 2, isClosing: true })], [positionAt(2, now() - 5)]);
  },
  draft: () => void (state.draftPrice.value = now() - 11),
  pair: () => void (state.draftPair.value = { upper: now() + 10, lower: now() - 9 }),
  preview: () => void (state.preview.value = { side: 1, entry: now() + 6, stop: now() - 11, target: now() + 40, quantity: 1, isReversing: false }),
  "no preview": () => void (state.preview.value = null),
  fills: () => desk.show(groups(), positions(), fills()),
  "refuse next": () => desk.refuseNext(),
  lost: () => void (state.connection.value = "lost"),
  live: () => void (state.connection.value = "live"),
  "desk down": () => state.trade.value !== null && void (state.trade.value = { ...state.trade.value, link: "down" }),
  "desk ready": () => state.trade.value !== null && void (state.trade.value = { ...state.trade.value, link: "ready" }),
  "tool on": () => void (state.activeTool.value = "line"),
  "tool off": () => void (state.activeTool.value = null),
};
const play = (names: string): void => {
  for (const name of names.split(",")) SCENES[name]?.();
};

function MainChart(): JSX.Element {
  const root = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    if (root.current === null) return undefined;
    const chart = createFiveMinuteChart(root.current, { isPhone: false });
    const detach = wanted.has("bare") ? () => undefined : attachOrders(chart, { isPhone: false });
    Object.assign(window, { __chart: chart, __detach: detach });
    return () => {
      detach();
      chart.dispose();
    };
  }, []);
  return <section class="chart" data-frame="5m" ref={root} />;
}

function SideChart({ frame }: { readonly frame: "15m" | "1h" }): JSX.Element {
  const root = useRef<HTMLElement>(null);
  useLayoutEffect(() => (root.current === null ? undefined : createSideChart(root.current, frame).dispose), [frame]);
  return <section class="chart" data-frame={frame} ref={root} />;
}

function Page(): JSX.Element {
  return (
    <div class="shell" data-layout="wide" data-can-trade="true">
      <header class="header">Orders on the chart</header>
      <main class="charts">
        <SideChart frame="15m" />
        <SideChart frame="1h" />
        <MainChart />
      </main>
      <aside class="panel">
        {Object.keys(SCENES).map((name) => (
          <button key={name} type="button" class="plain-key" onClick={() => play(name)}>
            {name}
          </button>
        ))}
      </aside>
      <Toasts />
      <QuestionDialog />
    </div>
  );
}

const page = document.getElementById("page");
if (page !== null) render(<Page />, page);
play(wanted.get("show") ?? "");
// For the scripts that take pictures and measure.
Object.assign(window, { __pachart: { live, state, desk, play } });
