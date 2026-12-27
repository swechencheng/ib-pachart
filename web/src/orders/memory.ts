/**
 * Where the chips lay a moment ago. When one goes, another can slide into its place, and a press that comes right then,
 * like the second one of a double click, was meant for the chip before.
 */

import { isRecent } from "../ui/aim.ts";
import type { Places } from "./layout.ts";
import type { Row } from "./rows.ts";

/** A place that a chip has left. */
interface Left {
  readonly key: string;
  readonly y: number;
  readonly at: number;
}

export interface Memory {
  /** The chips have new places. */
  note(rows: readonly Pick<Row, "key" | "kind">[], places: Places): void;
  /** Whether another chip than this one was at this height a moment ago. */
  hadOther(key: string, y: number, chipHeight: number): boolean;
}

export function createMemory(): Memory {
  let heights: ReadonlyMap<string, number> = new Map();
  let left: readonly Left[] = [];
  return {
    note(rows, places) {
      const at = performance.now();
      const now = heightsOf(rows, places);
      const gone = [...heights].filter(([key, y]) => now.get(key) !== y).map(([key, y]) => ({ key, y, at }));
      left = [...left.filter((place) => isRecent(place.at)), ...gone];
      heights = now;
    },
    hadOther: (key, y, chipHeight) =>
      left.some((place) => place.key !== key && isRecent(place.at) && Math.abs(place.y - y) <= chipHeight / 2),
  };
}

/** Only of what can be pressed: no press was meant for the preview or the position. */
function heightsOf(rows: readonly Pick<Row, "key" | "kind">[], places: Places): ReadonlyMap<string, number> {
  const pressable = rows.filter(({ kind }) => kind === "order" || kind === "draft");
  return new Map(
    pressable.flatMap(({ key }) => {
      const place = places.get(key);
      return place === undefined ? [] : [[key, place.y] as const];
    }),
  );
}
