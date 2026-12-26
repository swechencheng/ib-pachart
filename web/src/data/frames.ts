/** Longer bars made of the five-minute bars, so that all charts always agree. */

import { Listeners } from "./bars.ts";
import type { Bar, BarListener, BarSource } from "./types.ts";

export class FrameBars implements BarSource {
  readonly #source: BarSource;
  readonly #startOf: (time: number) => number;
  readonly #listeners = new Listeners();
  #bars: readonly Bar[] = [];

  /** `startOf` gives the start of the long bar a five-minute bar belongs to. */
  constructor(source: BarSource, startOf: (time: number) => number) {
    this.#source = source;
    this.#startOf = startOf;
    source.subscribe({ onReset: (keepView) => this.#reset(keepView), onBars: (from) => this.#update(from) });
  }

  get bars(): readonly Bar[] {
    return this.#bars;
  }

  subscribe(listener: BarListener): () => void {
    return this.#listeners.add(listener);
  }

  #reset(keepView: boolean): void {
    this.#bars = this.#joinedFrom(0);
    this.#listeners.reset(keepView);
  }

  #update(from: number): void {
    const changed = this.#source.bars[from];
    if (changed === undefined) return;
    const start = this.#startOf(changed.time);
    let first = from;
    while (first > 0 && this.#startOf(this.#source.bars[first - 1]?.time ?? 0) === start) first -= 1;
    let kept = this.#bars.length;
    while (kept > 0 && (this.#bars[kept - 1]?.time ?? 0) >= start) kept -= 1;
    this.#bars = [...this.#bars.slice(0, kept), ...this.#joinedFrom(first)];
    this.#listeners.changed(kept);
  }

  #joinedFrom(index: number): readonly Bar[] {
    const joined: Bar[] = [];
    for (const bar of this.#source.bars.slice(index)) {
      const start = this.#startOf(bar.time);
      const last = joined.at(-1);
      if (last?.time === start) joined[joined.length - 1] = extended(last, bar);
      else joined.push({ ...bar, time: start });
    }
    return joined;
  }
}

function extended(long: Bar, bar: Bar): Bar {
  return { ...long, high: Math.max(long.high, bar.high), low: Math.min(long.low, bar.low), close: bar.close };
}
