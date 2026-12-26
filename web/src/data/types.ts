/** Bars and where they come from. Prices are ticks, `time` is the start of the bar in epoch seconds. */

export const BAR_SECONDS = 300;

export interface Bar {
  readonly time: number;
  readonly open: number;
  readonly high: number;
  readonly low: number;
  readonly close: number;
}

export interface BarListener {
  /** A different series: first load, other symbol, roll. `keepView`: the same contract after a reconnect. */
  onReset(keepView: boolean): void;
  /** The bars from this index on are new or have changed. */
  onBars(from: number): void;
}

/** The five-minute bars of the watched symbol, oldest first, the one in progress included. */
export interface BarSource {
  readonly bars: readonly Bar[];
  subscribe(listener: BarListener): () => void;
}

/** A trade date with its hours, all epoch seconds; `rthOpen` equals `rthClose` on a day without regular hours. */
export interface Session {
  readonly date: string;
  readonly open: number;
  readonly close: number;
  readonly rthOpen: number;
  readonly rthClose: number;
}
