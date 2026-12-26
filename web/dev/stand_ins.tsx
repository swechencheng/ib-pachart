/** Simple charts and an empty panel, for looking at the frame of the page alone. */

import { CandlestickSeries, type IChartApi, type ISeriesApi, type UTCTimestamp } from "lightweight-charts";
import type { JSX } from "preact";
import { createLocalChart } from "../src/chart/create.ts";
import { type Frame, live } from "../src/data/live.ts";
import type { Bar } from "../src/data/types.ts";
import type { ShellParts } from "../src/ui/parts.ts";

const TICK = 0.25;

const toCandle = ({ time, open, high, low, close }: Bar) => ({
  time: time as UTCTimestamp,
  open: open * TICK,
  high: high * TICK,
  low: low * TICK,
  close: close * TICK,
});

interface PlainChart {
  readonly chart: IChartApi;
  readonly candles: ISeriesApi<"Candlestick">;
  dispose(): void;
}

function plainChart(root: HTMLElement, frame: Frame, isPhone: boolean): PlainChart {
  const canvas = document.createElement("div");
  canvas.className = "chart-canvas";
  const readout = document.createElement("div");
  readout.className = "readout";
  const name = document.createElement("strong");
  name.textContent = frame === "5m" ? "MESH7 5m" : frame;
  readout.append(name);
  root.append(canvas, readout);
  const { chart, dispose } = createLocalChart(canvas, { isMain: frame === "5m", isPhone });
  const candles = chart.addSeries(CandlestickSeries);
  const source = live.bars[frame];
  const reset = (): void => candles.setData(source.bars.slice(-400).map(toCandle));
  reset();
  const stop = source.subscribe({
    onReset: reset,
    onBars: (from) => source.bars.slice(from).forEach((bar) => candles.update(toCandle(bar))),
  });
  return {
    chart,
    candles,
    dispose() {
      stop();
      dispose();
      canvas.remove();
      readout.remove();
    },
  };
}

function StandInPanel(): JSX.Element {
  return <p>The trading panel comes here.</p>;
}

export const standIns: ShellParts = {
  createFiveMinuteChart(root, { isPhone }) {
    const plain = plainChart(root, "5m", isPhone);
    return {
      ...plain,
      root,
      bars: live.bars["5m"],
      sessions: () => live.sessions.peek().all,
      yOf: () => null,
      ticksAt: () => null,
      onPaint: () => () => {},
      holdScale: () => () => {},
    };
  },
  createSideChart: (root, frame) => plainChart(root, frame, false),
  attachOrders: () => () => {},
  loadDrawings: () => Promise.resolve({ attachDrawings: () => () => {} }),
  TradingPanel: StandInPanel,
};
