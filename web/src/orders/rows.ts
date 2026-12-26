/**
 * What the order layer shows: rows, each with one or two lines over the pane and a chip beside them. Orders, the
 * position, drafts and the preview are all rows, so that lines, chips and the pointer treat them alike.
 */

import type { ReadonlySignal } from "@preact/signals";

/** The colour says what a price stands for. */
export type Tone = "entry" | "stop" | "target" | "exit" | "position";

export interface Stroke {
  readonly price: number;
  readonly dash: "solid" | "dashed" | "dotted";
  readonly isThin: boolean;
  /** The price on the axis: `full` for an order at the broker, `hollow` for what is only wished or planned. */
  readonly label: "full" | "hollow" | "none";
}

export interface ChipKey {
  readonly text: string;
  /** For the ear and as a hint: what a press does. */
  readonly title: string;
  readonly look: "buy" | "sell" | "plain" | "close";
  /** Why it is off, as a sentence; empty when it is on. */
  readonly obstacle: string;
  readonly press: () => void;
}

/** Why a key is off while its command is on its way. */
export const WAITING = "Waiting for the server.";

/** Pulls a row to another price. One grip lives as long as one drag. */
export interface Grip {
  /** The price under the pointer. */
  move(price: number): void;
  /** The pointer has let go: the last price counts. */
  drop(): void;
  /** Everything as before; nothing is sent. */
  cancel(): void;
}

export interface Row {
  /** Stays the same while the row moves. */
  readonly key: string;
  readonly kind: "order" | "position" | "draft" | "preview";
  readonly tone: Tone;
  /** Where the chip belongs. */
  readonly price: number;
  /** The chip lies above its line (-1), below it (1), or on the side that is away from the last price (null). */
  readonly side: 1 | -1 | null;
  readonly strokes: readonly Stroke[];
  /** "Stop 2" */
  readonly name: string;
  /** "6903.50", for when the axis does not say it. */
  readonly priceText: string;
  /** Always show the price: it is changing, or it is what the chip is about. */
  readonly isPriceShown: boolean;
  /** "−$47.50", "risk $23.75", "sending"; a signal when it follows the market. */
  readonly amount: string | ReadonlySignal<string>;
  /** `hand`: being dragged. `wrong`: it may not be dropped here. `pending`: the server or the broker has to answer. */
  readonly state: "calm" | "hand" | "wrong" | "pending" | "unknown";
  readonly hint: string;
  readonly keys: readonly ChipKey[];
  readonly grip: Grip | null;
}
