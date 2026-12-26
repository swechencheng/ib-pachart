/**
 * The charts alone, with a made-up market. The address chooses what is special, for example
 * `/dev/charts.html?speed=40&symbol=MNQ&start=3600`; `start` is the time in seconds after the open of the session,
 * `phone` shows the one chart of the phone. The keys do what the server may do at any moment.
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
import { type Frame, live } from "../src/data/live.ts";
import type { Bar } from "../src/data/types.ts";
import type { InstrumentInfo } from "../src/protocol.ts";
import * as state from "../src/state.ts";
import { HoursChoice, LevelSwitches } from "../src/ui/switches.tsx";
import { MES, startWorld } from "./world.ts";

interface Other {
  readonly instrument: InstrumentInfo;
  readonly contract: string;
  /** How many of its ticks one tick of MES becomes. */
  readonly factor: number;
}
const OTHERS: Readonly<Record<string, Other>> = {
  MES: { instrument: MES, contract: "MESH7", factor: 1 },
  MNQ: { instrument: { ...MES, symbol: "MNQ", family: "NQ" }, contract: "MNQH7", factor: 3.9 },
  MBT: { instrument: { ...MES, symbol: "MBT", family: "MBT", tickSize: 5, decimals: 0 }, contract: "MBTF7", factor: 0.7 },
};

const wanted = new URLSearchParams(location.search);
const isPhone = wanted.has("phone");
const HOUR = 3600;

startWorld({ start: Number(wanted.get("start") ?? 20.4 * HOUR), ticksPerSecond: Number(wanted.get("speed") ?? 12) });
const original = live.store.bars;

function watch(symbol: string): void {
  const other = OTHERS[symbol];
  const { value } = state.market;
  if (other === undefined || value === null) return;
  const { instrument, contract, factor } = other;
  const scaled = (ticks: number): number => Math.round(ticks * factor);
  const bars = original.map((bar) => ({
    time: bar.time,
    open: scaled(bar.open),
    high: scaled(bar.high),
    low: scaled(bar.low),
    close: scaled(bar.close),
  }));
  batch(() => {
    state.market.value = { ...value, instrument, contract: { ...value.contract, name: contract } };
    live.store.reset(bars, false);
  });
}

/** A correction of the bars before the running one, as the feed sends it after every bar. */
function correct(): void {
  const wider = (bar: Bar): Bar => ({ ...bar, high: bar.high + 4, low: bar.low - 4 });
  live.store.put(live.store.bars.slice(-7, -1).map(wider));
}

function Keys(): JSX.Element {
  return (
    <>
      <LevelSwitches />
      <HoursChoice />
      {Object.keys(OTHERS).map((symbol) => (
        <button key={symbol} type="button" class="plain-key" onClick={() => watch(symbol)}>
          {symbol}
        </button>
      ))}
      <button type="button" class="plain-key" onClick={() => live.store.reset([...live.store.bars], true)}>
        Reconnect
      </button>
      <button type="button" class="plain-key" onClick={correct}>
        Correct
      </button>
    </>
  );
}

function Chart({ frame }: { readonly frame: Frame }): JSX.Element {
  const root = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    if (root.current === null) return undefined;
    if (frame !== "5m") return createSideChart(root.current, frame).dispose;
    const chart = createFiveMinuteChart(root.current, { isPhone });
    Object.assign(window, { __chart: chart });
    return chart.dispose;
  }, [frame]);
  return <section class="chart" data-frame={frame} data-tools={frame === "5m" && !isPhone} ref={root} />;
}

function Page(): JSX.Element {
  return (
    <div class="shell" data-layout={isPhone ? "phone" : "wide"} data-can-trade={!isPhone}>
      <header class="header">{!isPhone && <Keys />}</header>
      <main class="charts" data-alone={isPhone}>
        {!isPhone && <Chart frame="15m" />}
        {!isPhone && <Chart frame="1h" />}
        <Chart frame="5m" />
      </main>
      {!isPhone && <aside class="panel" />}
    </div>
  );
}

const page = document.getElementById("page");
const show = (): void => {
  if (page !== null) render(<Page />, page);
};
const hide = (): void => {
  if (page !== null) render(null, page);
};
watch(wanted.get("symbol") ?? "MES");
show();
// For the scripts that take pictures and measure.
Object.assign(window, { __pachart: { live, state }, __page: { show, hide, watch, correct } });
