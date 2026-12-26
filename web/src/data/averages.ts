/** The exponential average of the last 20 closes, on its own bars and on those of a shorter chart. */

import { indexAt } from "./bars.ts";
import type { Bar, BarSource } from "./types.ts";

export const AVERAGE_BARS = 20;
const WEIGHT = 2 / (AVERAGE_BARS + 1);

/** One value per bar of a chart, in ticks; null while there are too few bars. */
export interface LineValues {
  at(index: number): number | null;
}

/** The mean of the first 20 closes starts it. Follows its bars by itself. */
export class Average implements LineValues {
  readonly #source: BarSource;
  /** Grows and is cut here only; nobody else gets hold of it. */
  readonly #values: number[] = [];

  constructor(source: BarSource) {
    this.#source = source;
    source.subscribe({ onReset: () => this.#fill(0), onBars: (from) => this.#fill(from) });
    this.#fill(0);
  }

  at(index: number): number | null {
    return index < AVERAGE_BARS - 1 ? null : (this.#values[index] ?? null);
  }

  #fill(from: number): void {
    const { bars } = this.#source;
    this.#values.length = Math.min(from, this.#values.length);
    for (let index = this.#values.length; index < bars.length; index += 1) {
      this.#values.push(this.#next(bars, index));
    }
  }

  /** Before the 20th bar the plain mean of what is there, which makes the 20th value the seed. */
  #next(bars: readonly Bar[], index: number): number {
    const close = bars[index]?.close ?? 0;
    const previous = this.#values[index - 1];
    if (previous === undefined) return close;
    return index < AVERAGE_BARS ? previous + (close - previous) / (index + 1) : stepped(previous, close);
  }
}

/**
 * The average of a longer chart on the bars of a shorter one: at every bar the value the longer chart showed when
 * that bar closed. So the line is smooth, ends at the current value and never knows the future.
 */
export class HigherAverage implements LineValues {
  readonly #source: BarSource;
  readonly #long: BarSource;
  readonly #average: LineValues;

  constructor(source: BarSource, long: BarSource, average: LineValues) {
    this.#source = source;
    this.#long = long;
    this.#average = average;
  }

  at(index: number): number | null {
    const bar = this.#source.bars[index];
    if (bar === undefined) return null;
    const { bars } = this.#long;
    const next = indexAt(bars, bar.time + 1);
    const completed = this.#average.at(next - 2);
    return completed === null ? null : stepped(completed, bar.close);
  }
}

function stepped(previous: number, close: number): number {
  return previous + (close - previous) * WEIGHT;
}
