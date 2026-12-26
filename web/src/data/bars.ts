/** The five-minute bars as the server sends them, and the list the charts read. */

import type { BarColumns, BarRow } from "../protocol.ts";
import { BAR_SECONDS, type Bar, type BarListener, type BarSource } from "./types.ts";

/** The packing is described at `BarColumns`. */
export function unpackBars(columns: BarColumns): readonly Bar[] {
  const { t, o, h, l, c } = columns;
  if ([o, h, l, c].some((column) => column.length !== t.length)) {
    throw new Error("the columns of the bars are not equally long");
  }
  let slot = 0;
  let previousClose = 0;
  return t.map((distance, index) => {
    slot += distance;
    const open = previousClose + (o[index] ?? 0);
    const close = open + (c[index] ?? 0);
    previousClose = close;
    return {
      time: slot * BAR_SECONDS,
      open,
      high: Math.max(open, close) + (h[index] ?? 0),
      low: Math.min(open, close) - (l[index] ?? 0),
      close,
    };
  });
}

export function toBar([time, open, high, low, close]: BarRow): Bar {
  return { time, open, high, low, close };
}

/** The index of the first bar that starts at or after `time`; the number of bars when there is none. */
export function indexAt(bars: readonly Bar[], time: number): number {
  let low = 0;
  let high = bars.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if ((bars[middle]?.time ?? 0) < time) low = middle + 1;
    else high = middle;
  }
  return low;
}

/** Tells its listeners in the order in which they came, so that what is derived is ready before it is drawn. */
export class Listeners {
  #all: readonly BarListener[] = [];

  add(listener: BarListener): () => void {
    this.#all = [...this.#all, listener];
    return () => {
      this.#all = this.#all.filter((item) => item !== listener);
    };
  }

  reset(keepView: boolean): void {
    for (const listener of this.#all) listener.onReset(keepView);
  }

  changed(from: number): void {
    for (const listener of this.#all) listener.onBars(from);
  }
}

/** All bars of the watched symbol. */
export class BarStore implements BarSource {
  #bars: readonly Bar[] = [];
  readonly #listeners = new Listeners();

  get bars(): readonly Bar[] {
    return this.#bars;
  }

  subscribe(listener: BarListener): () => void {
    return this.#listeners.add(listener);
  }

  /** A snapshot. */
  reset(bars: readonly Bar[], keepView: boolean): void {
    this.#bars = bars;
    this.#listeners.reset(keepView);
  }

  /** Bars to put in place, oldest first: each one replaces the bar with the same start or is inserted. */
  put(bars: readonly Bar[]): void {
    const first = bars[0];
    if (first === undefined) return;
    const from = indexAt(this.#bars, first.time);
    this.#bars = [...this.#bars.slice(0, from), ...merged(this.#bars.slice(from), bars)];
    this.#listeners.changed(from);
  }
}

function merged(old: readonly Bar[], fresh: readonly Bar[]): readonly Bar[] {
  const times = new Set(fresh.map((bar) => bar.time));
  const kept = old.filter((bar) => !times.has(bar.time));
  return kept.length === 0 ? fresh : [...kept, ...fresh].sort((a, b) => a.time - b.time);
}
