/**
 * Where the chips lay a moment ago. When one goes, another can slide into its place, and a press that comes right then,
 * like the second one of a double click, was meant for the chip before.
 */

import { isRecent } from "../ui/aim.ts";
import type { Places } from "./layout.ts";

/** A place that a chip has left. */
interface Left {
  readonly key: string;
  readonly y: number;
  readonly at: number;
}

export interface Memory {
  /** The chips have new places. */
  note(before: Places, now: Places): void;
  /** Whether another chip than this one was at this height a moment ago. */
  hadOther(key: string, y: number, chipHeight: number): boolean;
}

export function createMemory(): Memory {
  let left: readonly Left[] = [];
  return {
    note(before, now) {
      const at = performance.now();
      const gone = [...before].filter(([key, { y }]) => now.get(key)?.y !== y).map(([key, { y }]) => ({ key, y, at }));
      left = [...left.filter((place) => isRecent(place.at)), ...gone];
    },
    hadOther: (key, y, chipHeight) =>
      left.some((place) => place.key !== key && isRecent(place.at) && Math.abs(place.y - y) <= chipHeight / 2),
  };
}
