/** The newest part of the bars. A chart holds no more than it needs, because every tick costs time for each bar it holds. */

import { indexAt, Listeners } from "../data/bars.ts";
import type { Bar, BarListener, BarSource } from "../data/types.ts";

/** The bar at index i here is the bar at the logical index i of the chart. */
export class WindowBars implements BarSource {
  readonly size: number;
  readonly #source: BarSource;
  readonly #listeners = new Listeners();
  readonly #unsubscribe: () => void;
  #start = 0;
  #bars: readonly Bar[] = [];

  constructor(source: BarSource, size: number) {
    this.size = size;
    this.#source = source;
    this.#unsubscribe = source.subscribe({
      onReset: (keepView) => this.#reset(keepView),
      onBars: (from) => this.#update(from),
    });
    this.#showFrom(this.#newest());
  }

  get bars(): readonly Bar[] {
    return this.#bars;
  }

  /** The index of the first bar in the source. */
  get start(): number {
    return this.#start;
  }

  subscribe(listener: BarListener): () => void {
    return this.#listeners.add(listener);
  }

  /** Takes in older bars; false when there are none. */
  grow(): boolean {
    if (this.#start === 0) return false;
    this.#showFrom(Math.max(0, this.#start - this.size));
    this.#listeners.changed(0);
    return true;
  }

  /** Lets go of all but the newest bars. */
  shrink(): void {
    if (this.#start === this.#newest()) return;
    this.#showFrom(this.#newest());
    this.#listeners.changed(0);
  }

  dispose(): void {
    this.#unsubscribe();
  }

  #reset(keepView: boolean): void {
    const start = this.#newest();
    this.#showFrom(keepView ? Math.min(start, this.#sameStart(start)) : start);
    this.#listeners.reset(keepView);
  }

  #update(from: number): void {
    const start = this.#sameStart(this.#newest());
    this.#showFrom(start);
    this.#listeners.changed(Math.max(0, from - start));
  }

  #newest(): number {
    return Math.max(0, this.#source.bars.length - this.size);
  }

  /** Where the first bar of the window is now: bars may have been put in before it. */
  #sameStart(otherwise: number): number {
    const first = this.#bars[0];
    return first === undefined ? otherwise : indexAt(this.#source.bars, first.time);
  }

  #showFrom(start: number): void {
    this.#start = start;
    this.#bars = this.#source.bars.slice(start);
  }
}
