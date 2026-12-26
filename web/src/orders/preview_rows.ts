/** What nobody can drag: the position, and what a key of the panel would do while the pointer is on it. */

import type { ReadonlySignal } from "@preact/signals";
import { moneyText, priceText, resultText } from "../format.ts";
import type { InstrumentInfo, Position } from "../protocol.ts";
import type { Preview } from "../state.ts";
import { intentOf, riskOf } from "../trade/intent.ts";
import { resultAt } from "../trade/lines.ts";
import type { Row, Tone } from "./rows.ts";

type Grid = Pick<InstrumentInfo, "tickSize" | "decimals">;

export interface PreviewFacts {
  readonly grid: Grid;
  readonly tickValue: number;
  /** Contracts of the next entry. */
  readonly quantity: number;
  readonly position: Position | null;
  readonly isReversing: boolean;
}

/** An area between two prices, from the newest bar to the right edge. */
export interface Tint {
  readonly from: number;
  readonly to: number;
  readonly tone: Tone;
}

export function positionRow({ quantity, average }: Position, grid: Grid, result: ReadonlySignal<string>): Row {
  const isLong = quantity > 0;
  return {
    key: "position",
    kind: "position",
    tone: "position",
    price: average,
    side: isLong ? 1 : -1,
    strokes: [{ price: average, dash: "dotted", isThin: false, label: "none" }],
    name: `${isLong ? "Long" : "Short"} ${Math.abs(quantity)}`,
    priceText: priceText(average, grid),
    isPriceShown: false,
    amount: result,
    state: "calm",
    hint: "",
    keys: [],
    grip: null,
  };
}

export function previewRows(preview: Preview, facts: PreviewFacts): readonly Row[] {
  const { side, entry, stop, target } = opened(preview, facts);
  const exitText = (price: number): string =>
    resultText(resultAt({ quantity: side * facts.quantity, average: entry }, price, facts.tickValue));
  const away = side === 1 ? -1 : 1;
  const rows = [previewRow("entry", entry, away, entryTexts(preview, facts), facts.grid)];
  if (stop !== null) rows.push(previewRow("stop", stop, side, ["Stop", exitText(stop)], facts.grid));
  if (target !== null) rows.push(previewRow("target", target, away, ["Target", exitText(target)], facts.grid));
  return rows;
}

export function previewTints(preview: Preview, facts: Pick<PreviewFacts, "position" | "isReversing">): readonly Tint[] {
  const { entry, stop, target } = opened(preview, facts);
  const tint = (to: number | null, tone: Tone): readonly Tint[] => (to === null ? [] : [{ from: entry, to, tone }]);
  return [...tint(stop, "stop"), ...tint(target, "target")];
}

/** An entry that only ends the position opens nothing, so there is nothing to protect. */
function opened(preview: Preview, facts: Pick<PreviewFacts, "position" | "isReversing">): Preview {
  const isExit = intentOf(preview.side, facts.position?.quantity ?? 0, facts.isReversing) === "exit";
  return isExit ? { ...preview, stop: null, target: null } : preview;
}

function entryTexts({ side, entry, stop }: Preview, facts: PreviewFacts): readonly [string, string] {
  const { quantity, position, tickValue, isReversing } = facts;
  const intent = intentOf(side, position?.quantity ?? 0, isReversing);
  if (position !== null && (intent === "exit" || intent === "reverse")) {
    return [intent === "exit" ? "Exit" : "Reverse", resultText(resultAt(position, entry, tickValue))];
  }
  const risk = stop === null ? "" : `risk ${moneyText(riskOf(entry, stop, quantity, tickValue))}`;
  return [`${side === 1 ? "Buy" : "Sell"} ${quantity}`, risk];
}

function previewRow(tone: Tone, price: number, side: 1 | -1, [name, amount]: readonly [string, string], grid: Grid): Row {
  return {
    key: `preview-${tone}`,
    kind: "preview",
    tone,
    price,
    side,
    strokes: [{ price, dash: "dashed", isThin: true, label: "hollow" }],
    name,
    priceText: priceText(price, grid),
    isPriceShown: false,
    amount,
    state: "calm",
    hint: "",
    keys: [],
    grip: null,
  };
}
