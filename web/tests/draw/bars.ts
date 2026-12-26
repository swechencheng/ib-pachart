/** A layer with everything that belongs to it, for the tests of what the trader presses. */

import { type Book, createBook } from "../../src/draw/book.ts";
import { type Commands, createCommands } from "../../src/draw/commands.ts";
import { createLayer, type DrawingLayer } from "../../src/draw/layer.ts";
import { barsFrom, createFakeChart, type FakeChart, TICK } from "./fake_chart.ts";
import { TEN } from "./samples.ts";

export interface Desk {
  readonly chart: FakeChart;
  readonly book: Book;
  readonly layer: DrawingLayer;
  readonly commands: Commands;
  /** The middle of the bar with this number. */
  x(index: number): number;
  y(ticks: number): number;
}

export function openDesk(): Desk {
  const chart = createFakeChart(barsFrom(TEN, 40));
  const book = createBook();
  const report = (what: string, error: unknown): void => {
    throw new Error(`${what}: ${String(error)}`);
  };
  const layer = createLayer(chart, book, { hours: () => "all", grid: { tickSize: TICK, decimals: 2 }, report });
  return {
    chart,
    book,
    layer,
    commands: createCommands(chart, layer, book),
    x: (index) => chart.chart.timeScale().logicalToCoordinate(index as never) ?? 0,
    y: (ticks) => chart.yOf(ticks) ?? 0,
  };
}
