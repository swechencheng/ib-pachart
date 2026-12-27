/** What the pointer is doing with the drawings, and how that ends: kept, or everything as it was before. */

import { type ReadonlySignal, signal } from "@preact/signals";
import type { PriceChart } from "../chart/api.ts";
import { inSight } from "./first_size.ts";
import type { Surface } from "./manager.ts";
import type { Sync } from "./sync.ts";
import type { ToolKind } from "./tools.ts";

export interface Gestures {
  /** A drawing is following the pointer. */
  readonly isMoving: ReadonlySignal<boolean>;
  /** The pointer that moves or places a drawing, null when there is none. */
  heldBy(): number | null;
  /** The library has moved something. */
  follow(): void;
  /** The library is through with the gesture: what the trader made goes into the book. */
  keep(): void;
  /** As if the trader had let go now. */
  finish(): void;
  /** Everything goes back to where it was, also the points of an unfinished drawing. False when nothing was going on. */
  cancel(): boolean;
  /** Take a tool, or put it away with null. */
  arm(kind: ToolKind | null): void;
  /** False when no tool was active. */
  putToolAway(): boolean;
}

/** `isWriting` tells whether the words of a text are still missing: then its field keeps the drawing. */
export function createGestures(chart: PriceChart, surface: Surface, sync: Sync, isWriting: () => boolean): Gestures {
  const { manager, heldBy } = surface;
  const isMoving = signal(false);

  const keep = (): void => {
    isMoving.value = false;
    if (isWriting()) return;
    const isPlaced = manager.tool() !== null; // else a copy, which has its size already
    sync.record(isPlaced ? (drawing) => inSight(drawing, chart) : undefined);
  };
  const cancel = (): boolean => {
    if (heldBy() === null && !surface.isPlacing()) return false;
    surface.release();
    manager.cancelPending();
    isMoving.value = false;
    sync.show();
    return true;
  };
  const arm = (kind: ToolKind | null): void => {
    cancel();
    if (kind !== null) manager.select([]);
    if (kind !== manager.tool()) manager.setTool(kind);
  };
  return {
    isMoving,
    heldBy,
    follow: () => void (isMoving.value = heldBy() !== null),
    keep,
    finish() {
      surface.release();
      keep();
    },
    cancel,
    arm,
    putToolAway() {
      const wasActive = manager.tool() !== null;
      arm(null);
      return wasActive;
    },
  };
}
