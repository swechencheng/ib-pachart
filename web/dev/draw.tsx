/**
 * The drawings, with a made-up market and a server that lives in this browser. The address chooses what is there at
 * first, for example `/dev/draw.html?show=all&orders&speed=0.001`; the keys in the header do what may happen at any
 * moment. The tools are loaded as the page does it.
 */

import "../src/styles/tokens.css";
import "../src/styles/base.css";
import "../src/styles/shell.css";
import "../src/styles/chart.css";
import "../src/styles/panel.css";
import { batch } from "@preact/signals";
import { type JSX, render } from "preact";
import { useLayoutEffect, useRef } from "preact/hooks";
import { createFiveMinuteChart } from "../src/chart/five.ts";
import { createSideChart } from "../src/chart/side.ts";
import { live } from "../src/data/live.ts";
import { listenToKeys } from "../src/keys.ts";
import { connectServer, server } from "../src/net/api.ts";
import { attachOrders } from "../src/orders/attach.ts";
import * as state from "../src/state.ts";
import { QuestionDialog } from "../src/ui/question.tsx";
import { HoursChoice } from "../src/ui/switches.tsx";
import { Toasts } from "../src/ui/toasts.tsx";
import { serveDrawings } from "./draw_server.ts";
import { createDesk, groupOf, legOf } from "./orders_desk.ts";
import { MES, startWorld } from "./world.ts";

const wanted = new URLSearchParams(location.search);
const HOUR = 3600;
const MONTH = "202703";

startWorld({ start: Number(wanted.get("start") ?? 14 * HOUR), ticksPerSecond: Number(wanted.get("speed") ?? 12) });
const desk = createDesk(server().nowMs);
connectServer(desk.api);
listenToKeys(window);
const drawings = serveDrawings(MONTH);

const barAt = (back: number) => live.store.bars.at(-1 - back);
type Place = readonly [back: number, ticks: number];

/** One of every kind around the newest bars. The prices count from the close of the bar at each place. */
function samples(): readonly object[] {
  const pointOf = ([back, ticks]: Place): readonly number[] => {
    const bar = barAt(back);
    return [bar?.time ?? 0, ((bar?.close ?? 0) + ticks) * MES.tickSize];
  };
  const entry = (kind: string, places: readonly Place[], more: object = {}): object => ({
    id: `sample-${kind}`,
    kind,
    points: places.map(pointOf),
    color: "white",
    width: 1,
    dashed: false,
    ...more,
  });
  return [
    entry("trend-line", [[62, 12], [46, 14]]),
    entry("ray", [[60, 66], [44, 80]], { color: "lime" }),
    entry("horizontal-line", [[3, -16]], { color: "grey", dashed: true }),
    entry("horizontal-ray", [[22, 24]], { color: "orchid" }),
    entry("parallel-channel", [[34, 12], [22, 10], [34, -14]]),
    entry("fib-retracement", [[18, -8], [12, 6]], { color: "lemon" }),
    entry("long-position", [[9, 22], [1, 22]], { stop: 14 * MES.tickSize, target: 28 * MES.tickSize }),
    entry("date-and-price-range", [[58, -10], [48, -52]], { color: "grey" }),
    entry("arrow", [[30, 50], [27, 26]], { color: "pink" }),
    entry("rectangle", [[40, -12], [34, -34]], { color: "grey" }),
    entry("text", [[30, 74]], { text: "failed breakout\nsecond entry" }),
  ];
}

/** So many lines across the chart, to see whether it stays fast. */
function crowd(count: number): readonly object[] {
  const now = barAt(0)?.close ?? 0;
  return Array.from({ length: count }, (_, index) => ({
    id: `crowd-${index}`,
    kind: (["trend-line", "parallel-channel", "fib-retracement", "rectangle", "long-position"] as const)[index % 5],
    points: [[index * 2 + 20, index], [index * 2 + 5, index - 14], [index * 2 + 20, index - 20]]
      .slice(0, index % 5 === 1 ? 3 : 2)
      .map(([back = 0, ticks = 0]) => [barAt(back)?.time ?? 0, (now + ticks - count / 2) * MES.tickSize]),
    color: "white",
    width: 1,
    dashed: false,
    stop: 3,
    target: 6,
  }));
}

const put = (entries: readonly unknown[]): void => drawings.put("ES", { version: 1, month: drawings.month, drawings: entries });

function watch(symbol: string, family: string): void {
  const { value } = state.market;
  if (value !== null) state.market.value = { ...value, symbol, instrument: { ...value.instrument, symbol, family } };
}

/** The next contract is active: its prices are higher, also those of the bars before. */
function roll(): void {
  const { value } = state.market;
  if (value === null) return;
  drawings.month = drawings.month === MONTH ? "202706" : "202709";
  const higher = (ticks: number): number => ticks + 230;
  const bars = live.store.bars.map((bar) => ({ ...bar, open: higher(bar.open), high: higher(bar.high), low: higher(bar.low), close: higher(bar.close) }));
  batch(() => {
    state.market.value = { ...value, contract: { ...value.contract, name: "MESM7", month: drawings.month } };
    live.store.reset(bars, false);
  });
}

function showOrders(): void {
  const now = barAt(0)?.close ?? 0;
  const legs = [legOf(11, "target", -1, now + 38), legOf(12, "stop", -1, now - 19)];
  desk.show([groupOf("long", 1, legs, { open: 1 })]);
}

const ACTIONS: Readonly<Record<string, () => void>> = {
  MES: () => watch("MES", "ES"),
  ES: () => watch("ES", "ES"),
  MNQ: () => watch("MNQ", "NQ"),
  Roll: roll,
  Well: () => void (drawings.mood = "well"),
  Slow: () => void (drawings.mood = "slow"),
  Down: () => void (drawings.mood = "down"),
  Question: () => void state.askTrader({ title: "Buy at the market?", text: "Only a dialog of the playground.", yes: "Yes", isHeld: false }),
  Samples: () => (put(samples()), location.reload()),
};

function MainChart(): JSX.Element {
  const root = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    if (root.current === null) return undefined;
    const chart = createFiveMinuteChart(root.current, { isPhone: false });
    const stopOrders = wanted.has("orders") ? attachOrders(chart, { isPhone: false }) : () => undefined;
    let stopDrawings = (): void => undefined;
    if (!wanted.has("bare")) {
      void import("../src/draw/attach.ts").then(({ attachDrawings }) => {
        stopDrawings = attachDrawings(chart);
        Object.assign(window, { __detach: stopDrawings });
      });
    }
    Object.assign(window, { __chart: chart });
    return () => {
      stopDrawings();
      stopOrders();
      chart.dispose();
    };
  }, []);
  return (
    <section class="chart" data-frame="5m" data-tools="true" ref={root}>
      <Toasts />
    </section>
  );
}

function SideChart({ frame }: { readonly frame: "15m" | "1h" }): JSX.Element {
  const root = useRef<HTMLElement>(null);
  useLayoutEffect(() => (root.current === null ? undefined : createSideChart(root.current, frame).dispose), [frame]);
  return <section class="chart" data-frame={frame} ref={root} />;
}

function Page(): JSX.Element {
  return (
    <div class="shell" data-layout="wide" data-can-trade="true">
      <header class="header">
        <HoursChoice />
        {Object.entries(ACTIONS).map(([name, act]) => (
          <button key={name} type="button" class="plain-key" onClick={act}>
            {name}
          </button>
        ))}
      </header>
      <main class="charts">
        <SideChart frame="15m" />
        <SideChart frame="1h" />
        <MainChart />
      </main>
      <aside class="panel">
        <input class="field" aria-label="A field of the panel" />
      </aside>
      <QuestionDialog />
    </div>
  );
}

const shown = wanted.get("show");
if (shown === "all") put(samples());
else if (shown === "crowd") put(crowd(Number(wanted.get("count") ?? 50)));
else if (shown === "none") put([]);
if (wanted.has("orders")) showOrders();
const page = document.getElementById("page");
if (page !== null) render(<Page />, page);
// For the scripts that take pictures and measure.
Object.assign(window, { __pachart: { live, state, drawings }, __act: ACTIONS });
