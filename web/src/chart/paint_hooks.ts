/** Lets others work inside every paint of a chart, when all coordinates are final. */

import type { IPrimitivePaneView, ISeriesPrimitive, Time } from "lightweight-charts";
import { guarded } from "./guard.ts";

export interface PaintHooks {
  /** Draws nothing. Being drawn is what it is for. */
  readonly primitive: ISeriesPrimitive<Time>;
  add(hook: () => void): () => void;
}

export function createPaintHooks(): PaintHooks {
  let hooks: readonly (() => void)[] = [];
  const renderer = {
    draw() {
      for (const hook of hooks) hook();
    },
  };
  const views: readonly IPrimitivePaneView[] = [{ zOrder: () => "bottom", renderer: () => renderer }];
  return {
    primitive: { paneViews: () => views },
    add(hook) {
      const safe = guarded("a layer on the chart", hook);
      hooks = [...hooks, safe];
      return () => {
        hooks = hooks.filter((item) => item !== safe);
      };
    },
  };
}
