/** The drawings of the watched index, with what can be taken back and done again. Everything else shows or saves them. */

import { batch, computed, type ReadonlySignal, signal } from "@preact/signals";
import { areSameDrawings, type Drawing, shifted } from "./drawing.ts";

const MAX_STEPS = 100;

type List = readonly Drawing[];

export interface Steps {
  /** Oldest first. */
  readonly past: readonly List[];
  readonly present: List;
  /** The next one first. */
  readonly future: readonly List[];
}

export interface Book {
  readonly drawings: ReadonlySignal<List>;
  /** A step of the trader. */
  record(next: List): void;
  /** False when there is nothing to take back. */
  undo(): boolean;
  redo(): boolean;
  /** What the server knows. The steps stay when it is what the page knows already. */
  open(drawings: List): void;
  /** The chart shows another contract, whose prices are higher by so many ticks. */
  shift(ticks: number): void;
  /** All shifts together, for a drawing that is not in the book yet. */
  readonly shiftedBy: ReadonlySignal<number>;
  /** The last `count` steps in each direction, to go on with them after a refresh. */
  steps(count: number): Steps;
  restore(steps: Steps): void;
}

const EMPTY: Steps = { past: [], present: [], future: [] };

export function createBook(): Book {
  const steps = signal(EMPTY);
  const shiftedBy = signal(0);
  return {
    drawings: computed(() => steps.value.present),
    record(next) {
      const { past, present } = steps.peek();
      if (areSameDrawings(present, next)) return;
      steps.value = { past: [...past, present].slice(-MAX_STEPS), present: next, future: [] };
    },
    undo() {
      const { past, present, future } = steps.peek();
      const previous = past.at(-1);
      if (previous === undefined) return false;
      steps.value = { past: past.slice(0, -1), present: previous, future: [present, ...future] };
      return true;
    },
    redo() {
      const { past, present, future } = steps.peek();
      const next = future[0];
      if (next === undefined) return false;
      steps.value = { past: [...past, present], present: next, future: future.slice(1) };
      return true;
    },
    open(drawings) {
      if (!areSameDrawings(steps.peek().present, drawings)) steps.value = { ...EMPTY, present: drawings };
    },
    shift(ticks) {
      const { past, present, future } = steps.peek();
      const move = (list: List): List => shifted(list, ticks);
      batch(() => {
        steps.value = { past: past.map(move), present: move(present), future: future.map(move) };
        shiftedBy.value += ticks;
      });
    },
    shiftedBy,
    steps(count) {
      const { past, present, future } = steps.peek();
      return { past: past.slice(-count), present, future: future.slice(0, count) };
    },
    restore(carried) {
      steps.value = carried;
    },
  };
}
