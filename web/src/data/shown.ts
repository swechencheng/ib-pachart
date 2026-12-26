/** The bars on the charts: all of them, or only those of the regular hours. */

import { effect, type ReadonlySignal, untracked } from "@preact/signals";
import { indexAt, Listeners } from "./bars.ts";
import { type Hours, isRegular, type SessionIndex } from "./sessions.ts";
import type { Bar, BarListener, BarSource } from "./types.ts";

export class ShownBars implements BarSource {
  readonly #source: BarSource;
  readonly #sessions: () => SessionIndex;
  readonly #hours: ReadonlySignal<Hours>;
  readonly #listeners = new Listeners();
  #regular: readonly Bar[] = [];

  constructor(source: BarSource, sessions: () => SessionIndex, hours: ReadonlySignal<Hours>) {
    this.#source = source;
    this.#sessions = sessions;
    this.#hours = hours;
    source.subscribe({ onReset: (keepView) => this.#reset(keepView), onBars: (from) => this.#update(from) });
    let shown = hours.peek();
    effect(() => {
      if (hours.value === shown) return;
      shown = hours.value;
      untracked(() => this.#reset(false));
    });
  }

  get bars(): readonly Bar[] {
    return this.#hours.peek() === "all" ? this.#source.bars : this.#regular;
  }

  subscribe(listener: BarListener): () => void {
    return this.#listeners.add(listener);
  }

  #reset(keepView: boolean): void {
    this.#regular = this.#hours.peek() === "all" ? [] : this.#regularFrom(0);
    this.#listeners.reset(keepView);
  }

  #update(from: number): void {
    if (this.#hours.peek() === "all") {
      this.#listeners.changed(from);
      return;
    }
    const start = this.#source.bars[from]?.time;
    if (start === undefined) return;
    const kept = indexAt(this.#regular, start);
    const fresh = this.#regularFrom(from);
    if (fresh.length === 0 && kept === this.#regular.length) return;
    this.#regular = [...this.#regular.slice(0, kept), ...fresh];
    this.#listeners.changed(Math.min(kept, this.#regular.length - 1));
  }

  #regularFrom(index: number): readonly Bar[] {
    const sessions = this.#sessions();
    return this.#source.bars.slice(index).filter((bar) => {
      const session = sessions.at(bar.time);
      return session !== null && isRegular(session, bar.time);
    });
  }
}
