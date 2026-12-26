import { expect, test } from "vitest";
import { areSameDrawings, isSameDrawing, shifted, withLook } from "../../src/draw/drawing.ts";
import { ALL_KINDS, at, drawingOf, line } from "./samples.ts";

test("a shift moves every point and leaves distances and times alone", () => {
  const [position] = shifted([drawingOf("long-position", [at(0, 100), at(9, 100)], { exits: { stop: 8, target: 16 } })], 25);

  expect(position?.points).toEqual([at(0, 125), at(9, 125)]);
  expect(position?.exits).toEqual({ stop: 8, target: 16 });
});

test("a shift by nothing gives the same list", () => {
  const drawings = [line("one")];

  expect(shifted(drawings, 0)).toBe(drawings);
});

test("a copy is the same drawing", () => {
  for (const drawing of ALL_KINDS) expect(isSameDrawing(drawing, structuredClone(drawing))).toBe(true);
});

test.each([
  ["another id", { id: "b" }],
  ["another kind", { kind: "arrow" }],
  ["another price", { points: [at(0, 101), at(5, 120)] }],
  ["another time", { points: [at(1, 100), at(5, 120)] }],
  ["fewer points", { points: [at(0, 100)] }],
  ["another colour", { look: { color: "pink", width: 1, isDashed: false } }],
  ["another width", { look: { color: "white", width: 2, isDashed: false } }],
  ["dashes", { look: { color: "white", width: 1, isDashed: true } }],
  ["a lock", { isLocked: true }],
  ["another text", { text: "x" }],
  ["exits", { exits: { stop: 1, target: 2 } }],
] as const)("%s makes it another drawing", (_what, change) => {
  const drawing = drawingOf("trend-line", [at(0, 100), at(5, 120)]);

  expect(isSameDrawing(drawing, { ...drawing, ...change })).toBe(false);
});

test("lists are the same when they hold the same drawings in the same order", () => {
  const [one, two] = [line("one"), line("two")];

  expect(areSameDrawings([one, two], [{ ...one }, { ...two }])).toBe(true);
  expect(areSameDrawings([one, two], [two, one])).toBe(false);
  expect(areSameDrawings([one, two], [one])).toBe(false);
});

test("a change of the look keeps what is not mentioned", () => {
  expect(withLook(line("one"), { color: "lime" }).look).toEqual({ color: "lime", width: 1, isDashed: false });
});
