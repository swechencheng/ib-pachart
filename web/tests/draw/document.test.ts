import { expect, test } from "vitest";
import { readDocument, writeDocument } from "../../src/draw/document.ts";
import { ALL_KINDS, at, drawingOf, line, PLAIN, TEN } from "./samples.ts";

const QUARTER = 0.25;
const answer = (drawings: unknown, more: object = {}): unknown => ({
  version: 1,
  month: "202703",
  shift: 0,
  drawings,
  ...more,
});
const entry = (more: object = {}): object => ({
  id: "one",
  kind: "trend-line",
  points: [
    [TEN, 6910],
    [TEN + 300, 6911.25],
  ],
  color: "white",
  width: 1,
  dashed: false,
  ...more,
});
const readOne = (more: object): unknown => readDocument(answer([entry(more)]), QUARTER)?.drawings[0];

test("what is written can be read again, for every kind of drawing", () => {
  const written = JSON.parse(JSON.stringify(writeDocument("202703", ALL_KINDS, QUARTER))) as object;

  const read = readDocument({ ...written, shift: 0 }, QUARTER);

  expect(read).toEqual({ month: "202703", shift: 0, drawings: ALL_KINDS, damaged: 0 });
});

test("the document has the fields the server takes, and decimal prices", () => {
  const written = writeDocument("202703", [drawingOf("horizontal-line", [at(0, 27_641)])], QUARTER);

  expect(Object.keys(written).sort()).toEqual(["drawings", "month", "version"]);
  expect(written.drawings).toEqual([
    { id: "a-horizontal-line", kind: "horizontal-line", points: [[TEN, 6910.25]], color: "white", width: 1, dashed: false },
  ]);
});

test("a price between two ticks goes to the nearest one", () => {
  expect(readOne({ points: [[TEN, 6910.1], [TEN + 300, 6911.2]] })).toMatchObject({ points: [at(0, 27_640), at(1, 27_645)] });
});

test.each([
  ["no object", 7],
  ["null", null],
  ["no id", entry({ id: "" })],
  ["a kind without a tool", entry({ kind: "gann-fan" })],
  ["too few points", entry({ points: [[TEN, 6910]] })],
  ["too many points", entry({ points: [[TEN, 1], [TEN, 2], [TEN, 3]] })],
  ["no points", entry({ points: undefined })],
  ["a point without a price", entry({ points: [[TEN, null], [TEN, 6910]] })],
  ["a price that is no number", entry({ points: [[TEN, "6910"], [TEN, 6910]] })],
  ["a time that is no number", entry({ points: [["now", 6910], [TEN, 6910]] })],
  ["a position without exits", entry({ kind: "long-position" })],
  ["a position with a stop at the entry", entry({ kind: "long-position", stop: 0, target: 4 })],
  ["a text without words", entry({ kind: "text", points: [[TEN, 6910]], text: "  " })],
])("an entry with %s is left out, the good ones stay", (_what, damaged) => {
  const read = readDocument(answer([damaged, entry({ id: "good" })]), QUARTER);

  expect(read?.drawings.map((drawing) => drawing.id)).toEqual(["good"]);
  expect(read?.damaged).toBe(1);
});

test("of two entries with the same id the first one counts", () => {
  const read = readDocument(answer([entry({ color: "lime" }), entry({ color: "pink" })]), QUARTER);

  expect(read?.drawings.map((drawing) => drawing.look.color)).toEqual(["lime"]);
  expect(read?.damaged).toBe(1);
});

test("a look that does not exist becomes the plain one", () => {
  expect(readOne({ color: "red", width: 9, dashed: "yes" })).toMatchObject({ look: PLAIN });
});

test.each([[undefined], [null], ["{"], [[]], [{}]])("%j cannot be read at all", (raw) => {
  expect(readDocument(raw, QUARTER)).toBeNull();
});

test.each([
  ["another version", { version: 2 }],
  ["a list that is none", { drawings: {} }],
  ["a month that is none", { month: 202703 }],
  ["a shift that is none", { shift: "4" }],
  ["a shift of half a tick", { shift: 0.5 }],
])("a document with %s cannot be read", (_what, change) => {
  expect(readDocument({ ...(answer([]) as object), ...change }, QUARTER)).toBeNull();
});

test("a shift can be unknown", () => {
  expect(readDocument(answer([], { shift: null }), QUARTER)?.shift).toBeNull();
});

test("a lock and a text are only written where they are", () => {
  const [plain, locked] = writeDocument("202703", [line("a"), { ...line("b"), isLocked: true }], QUARTER).drawings;

  expect(plain).not.toHaveProperty("locked");
  expect(plain).not.toHaveProperty("text");
  expect(locked).toHaveProperty("locked", true);
});
