import { signal } from "@preact/signals";
import { expect, test } from "vitest";
import { positionRow, previewRows, type PreviewFacts, previewTints } from "../../src/orders/preview_rows.ts";
import type { Preview } from "../../src/state.ts";
import { MES, positionOf } from "../fake_page.ts";

const BUY: Preview = { side: 1, entry: 27648, stop: 27631, target: 27682, quantity: 2, isReversing: false };
const SELL: Preview = { ...BUY, side: -1, entry: 27631, stop: 27648, target: null };

const texts = (preview: Preview, values: Partial<PreviewFacts> = {}): readonly string[] =>
  previewRows(preview, { grid: MES, tickValue: 1.25, position: null, ...values }).map(
    (row) => `${row.name} at ${row.priceText}: ${String(row.amount)}`,
  );

test("a preview shows the entry with its risk, the stop and the target with their results", () => {
  expect(texts(BUY)).toEqual(["Buy 2 at 6912.00: risk $42.50", "Stop at 6907.75: −$42.50", "Target at 6920.50: +$85.00"]);
});

test("the preview of a sale is mirrored", () => {
  expect(texts(SELL)).toEqual([
    "Sell 2 at 6907.75: risk $42.50",
    "Stop at 6912.00: −$42.50",
  ]);
});

test("an entry against the position ends it: the chip says with which result", () => {
  const position = positionOf(1, 27620);

  expect(texts({ ...SELL, stop: null }, { position })).toEqual(["Exit at 6907.75: +$13.75"]);
});

test("an entry that turns the position around says so and keeps its exits", () => {
  const position = positionOf(1, 27620);

  expect(texts({ ...SELL, isReversing: true }, { position })).toEqual([
    "Reverse at 6907.75: +$13.75",
    "Stop at 6912.00: −$42.50",
  ]);
});

test("more contracts in the direction of the position are an entry with a risk of its own", () => {
  expect(texts(BUY, { position: positionOf(1, 27620) })).toEqual(texts(BUY));
});

test("an entry without a stop has no risk to show", () => {
  expect(texts({ ...BUY, stop: null, target: null })).toEqual(["Buy 2 at 6912.00: "]);
});

test("the lines of a preview are dashed, cannot be touched and lie away from the trade", () => {
  const rows = previewRows(BUY, { grid: MES, tickValue: 1.25, position: null });

  expect(rows.map((row) => [row.key, row.side, row.tone])).toEqual([
    ["preview-entry", -1, "entry"],
    ["preview-stop", 1, "stop"],
    ["preview-target", -1, "target"],
  ]);
  for (const row of rows) {
    expect(row).toMatchObject({ kind: "preview", grip: null, keys: [] });
    expect(row.strokes).toEqual([{ price: row.price, dash: "dashed", isThin: true, label: "hollow" }]);
  }
});

test("risk and profit are areas between the entry and its exits", () => {
  expect(previewTints(BUY, null)).toEqual([
    { from: 27648, to: 27631, tone: "stop" },
    { from: 27648, to: 27682, tone: "target" },
  ]);
  expect(previewTints({ ...BUY, target: null }, null)).toHaveLength(1);
});

test("an entry that only ends the position opens nothing, so it has no exits and no areas", () => {
  const position = positionOf(-1, 27660);

  expect(texts(BUY, { position })).toEqual(["Exit at 6912.00: +$15.00"]);
  expect(previewTints(BUY, position)).toEqual([]);
});

test("the position is a dotted line without a label that nobody can drag", () => {
  const result = signal("+$15.00");

  const row = positionRow(positionOf(2, 27633.5), MES, result);

  expect(row).toMatchObject({ key: "position", kind: "position", tone: "position", price: 27633.5, side: 1, name: "Long 2", grip: null });
  expect(row.strokes).toEqual([{ price: 27633.5, dash: "dotted", isThin: false, label: "none" }]);
  expect(row.amount).toBe(result);
  expect(positionRow(positionOf(-3), MES, result)).toMatchObject({ name: "Short 3", side: -1 });
});
