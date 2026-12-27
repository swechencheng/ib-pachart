/** Carries every change of the bars into the chart: at the pace it can show, and not at all while nobody sees it. */

import type { Glide } from "./glide.ts";
import type { Pace } from "./pace.ts";
import type { WindowBars } from "./window.ts";
import type { SeriesWriter } from "./writer.ts";

export interface FeedOptions {
  readonly bars: WindowBars;
  readonly writer: SeriesWriter;
  readonly glide: Glide;
  readonly pace: (run: (now: number) => void) => Pace;
  /** Called after other bars have been written. */
  readonly onReset: (keepView: boolean) => void;
}

export interface Feed {
  /** To be called in every paint of the chart. */
  painted(): void;
  dispose(): void;
}

export function createFeed({ bars, writer, glide, pace: paceOf, onReset }: FeedOptions): Feed {
  /** The first bar that has changed since the last write. */
  let changed: number | null = null;
  /** Other bars have come while nobody saw the chart. */
  let missed: { readonly keepView: boolean } | null = null;

  const write = (now: number): void => {
    const newest = bars.bars.at(-1);
    if (newest === undefined) return;
    const from = changed ?? bars.bars.length - 1;
    changed = null;
    const close = glide.next(newest, now);
    if (close !== newest.close) pace.ask(); // before the write, see everyFrame()
    writer.write(from, close);
  };
  const pace = paceOf(write);

  const reset = (keepView: boolean): void => {
    pace.cancel();
    glide.jump(bars.bars.at(-1));
    changed = null;
    missed = null;
    writer.reset(keepView);
    onReset(keepView);
  };

  const unsubscribe = bars.subscribe({
    // The library scrolls only when it paints. In a hidden page the next change would find the picture at its old place.
    onReset(keepView) {
      if (document.hidden) missed = { keepView: keepView && missed?.keepView !== false };
      else reset(keepView);
    },
    onBars(from) {
      changed = Math.min(changed ?? from, from);
      if (document.hidden) return;
      // The other layers find a bar by its place on the chart, so a change of the places cannot wait.
      if (writer.isInPlace()) pace.ask();
      else write(performance.now());
    },
  });
  const onVisibility = (): void => {
    if (document.hidden) {
      pace.cancel();
    } else if (missed !== null) {
      reset(missed.keepView);
    } else {
      glide.jump(bars.bars.at(-1));
      write(performance.now());
    }
  };
  document.addEventListener("visibilitychange", onVisibility);
  glide.jump(bars.bars.at(-1));
  writer.reset(false);

  return {
    painted: pace.painted,
    dispose() {
      unsubscribe();
      document.removeEventListener("visibilitychange", onVisibility);
      pace.cancel();
      writer.dispose();
    },
  };
}
