import { expect, test } from "vitest";
import { type PaneFrame, placeChips, type Placeable, type Places } from "../../src/orders/layout.ts";
import { stroke } from "./build.ts";

/** Chips of 20 px in a pane of 400 px in which a price is its own y coordinate. */
const pane = (values: Partial<PaneFrame> = {}): PaneFrame => ({
  top: 0,
  height: 400,
  chipHeight: 20,
  lastY: null,
  yOf: (ticks) => ticks,
  steady: null,
  ...values,
});

const row = (key: string, price: number, side: Placeable["side"] = 1, values: Partial<Placeable> = {}): Placeable => ({
  key,
  price,
  side,
  kind: "order",
  strokes: [stroke(price)],
  ...values,
});
/** It comes and goes with the pointer. */
const preview = (key: string, price: number, side: Placeable["side"]): Placeable => row(key, price, side, { kind: "preview" });

const NEXT = 22; // one chip and the gap
const NOTHING: Places = new Map();

const yOf = (places: Places, key: string): number => Math.round((places.get(key)?.y ?? Number.NaN) * 10) / 10;

test("a chip touches its line from the side that is away from the market", () => {
  const places = placeChips([row("stop", 300, 1), row("target", 100, -1)], pane(), NOTHING);

  expect(places.get("stop")).toMatchObject({ lineY: 300, y: 311, edge: null });
  expect(places.get("target")).toMatchObject({ lineY: 100, y: 89, edge: null });
});

test("of two chips at one line the one above it is the upper one, whichever comes first", () => {
  const places = placeChips([row("stop", 200, 1), row("entry", 200, -1)], pane(), NOTHING);

  expect([yOf(places, "entry"), yOf(places, "stop")]).toEqual([189, 211]);
});

test("chips of equal prices line up away from their line", () => {
  const below = placeChips([row("a", 300, 1), row("b", 300, 1)], pane(), NOTHING);
  const above = placeChips([row("a", 300, -1), row("b", 300, -1)], pane(), NOTHING);

  expect(["b", "a"].map((key) => Math.round(yOf(below, key)))).toEqual([311, 311 + NEXT]);
  expect(["b", "a"].map((key) => Math.round(yOf(above, key)))).toEqual([289, 289 - NEXT]);
});

test.each([
  ["below", 1],
  ["above", -1],
] as const)("next to the line is the order that works, the one that waits is farther away: %s", (_, side) => {
  const waiting = row("waits", 300, side, { strokes: [stroke(300, { dash: "dashed" })] });

  for (const rows of [[row("works", 300, side), waiting], [waiting, row("works", 300, side)]]) {
    const places = placeChips(rows, pane(), NOTHING);

    expect(["works", "waits"].map((key) => Math.round(yOf(places, key)))).toEqual([300 + side * 11, 300 + side * (11 + NEXT)]);
  }
});

test("only a chip that had to move away from its line is apart from it", () => {
  const places = placeChips([row("pushed", 300), row("beside", 300), row("at the edge", 900), row("on its line", 4, -1)], pane(), NOTHING);

  expect([...places].filter(([, place]) => place.isApart).map(([key]) => key)).toEqual(["pushed"]);
});

test("chips keep the order of their lines, so that none lies on the line of another one", () => {
  const places = placeChips([row("lower line", 215, -1), row("upper line", 200, 1)], pane(), NOTHING);

  expect(yOf(places, "upper line")).toBeLessThan(204);
  expect(yOf(places, "lower line") - yOf(places, "upper line")).toBeCloseTo(NEXT, 1);
});

test("a line outside of the visible prices has its chip at the edge, the farthest one outermost", () => {
  const rows = [row("near", -50, -1), row("far", -500, -1), row("stop", 900, 1)];

  const places = placeChips(rows, pane(), NOTHING);

  expect(places.get("far")).toMatchObject({ y: 10, edge: "up", lineY: -500 });
  expect(places.get("near")).toMatchObject({ y: 10 + NEXT, edge: "up" });
  expect(places.get("stop")).toMatchObject({ y: 390, edge: "down" });
});

test("a line just inside of the pane is not at the edge, but its chip stays inside", () => {
  expect(placeChips([row("a", 4, -1)], pane(), NOTHING).get("a")).toMatchObject({ y: 10, edge: null });
});

test("no chip hides the readout at the top of the pane", () => {
  const rows = [row("beyond", -50, -1), row("inside", 5, -1), preview("preview", -300, -1)];

  const places = placeChips(rows, pane({ top: 30 }), NOTHING);

  expect(["beyond", "inside", "preview"].map((key) => yOf(places, key))).toEqual([40, 40 + NEXT, 40 + 2 * NEXT]);
  expect(places.get("inside")).toMatchObject({ edge: null });
});

test("the room above the last price ends at the readout", () => {
  const rows = [row("a", 50, -1)];

  expect(yOf(placeChips(rows, pane({ top: 30, lastY: 58 }), NOTHING), "a")).toBeLessThan(58);
  expect(yOf(placeChips(rows, pane({ top: 30, lastY: 52 }), NOTHING), "a")).toBeCloseTo(52 + 16, 1);
});

test("a last price beside the readout pushes nobody away", () => {
  expect(yOf(placeChips([row("a", 12, 1)], pane({ top: 30, lastY: 10 }), NOTHING), "a")).toBe(40);
});

test("an empty chart has no places", () => {
  expect(placeChips([row("a", 100)], pane({ yOf: () => null }), NOTHING).size).toBe(0);
});

test("no chip lies on the last price", () => {
  const below = placeChips([row("a", 195, 1)], pane({ lastY: 200 }), NOTHING);
  const above = placeChips([row("a", 195, 1)], pane({ lastY: 210 }), NOTHING);

  expect(yOf(below, "a")).toBeCloseTo(216, 1); // half a chip, the gap and 4 px of air
  expect(yOf(above, "a")).toBeCloseTo(194, 1);
});

test("a chip stays on its side of the last price while the price swings around it", () => {
  let places = placeChips([row("a", 195, 1)], pane({ lastY: 200 }), NOTHING);

  for (const lastY of [204, 209, 214, 218, 203, 220]) {
    places = placeChips([row("a", 195, 1)], pane({ lastY }), places);
    expect(yOf(places, "a")).toBeCloseTo(lastY + 16, 1);
  }

  places = placeChips([row("a", 195, 1)], pane({ lastY: 223 }), places);
  expect(yOf(places, "a")).toBeCloseTo(206, 1);
});

test("when there is no room above the last price a chip goes below it", () => {
  const rows = [row("a", 5, -1), row("b", 15, -1)];

  const places = placeChips(rows, pane({ lastY: 40 }), NOTHING);

  expect(yOf(places, "a")).toBe(10);
  expect(yOf(places, "b")).toBeCloseTo(56, 1);
});

test("when there is no room below the last price a chip goes above it", () => {
  const rows = [row("a", 385, 1), row("b", 395, 1)];

  const places = placeChips(rows, pane({ lastY: 360 }), NOTHING);

  expect(yOf(places, "a")).toBeCloseTo(344, 1);
  expect(yOf(places, "b")).toBe(390);
});

test("a chip that had to change to the other side of the last price does not come back for a pixel", () => {
  const rows = [row("a", 5, -1), row("b", 15, -1)];
  const crowded = placeChips(rows, pane({ lastY: 47 }), NOTHING);

  expect(yOf(placeChips(rows, pane({ lastY: 49 }), crowded), "b")).toBeCloseTo(65, 1);
  expect(yOf(placeChips(rows, pane({ lastY: 49 }), NOTHING), "b")).toBeCloseTo(32, 0);
  expect(yOf(placeChips(rows, pane({ lastY: 70 }), crowded), "b")).toBeCloseTo(32, 0);
});

test("chips on one side of the last price keep the order of their lines, whatever has brought them there", () => {
  const rows = [row("upper", 380, 1), row("lower", 384, -1), row("lowest", 390, 1)];
  const before = placeChips(rows, pane({ lastY: 398 }), NOTHING);

  // One of them is still above the price, the others have to come back because there is no room below it.
  const places = placeChips(rows, pane({ lastY: 370 }), before);

  expect(rows.map(({ key }) => yOf(places, key))).toEqual([354 - 2 * NEXT, 354 - NEXT, 354]);
});

test("the same holds below the last price", () => {
  const rows = [row("highest", 10, -1), row("upper", 16, 1), row("lower", 20, -1)];
  const before = placeChips(rows, pane({ lastY: 2 }), NOTHING);

  const places = placeChips(rows, pane({ lastY: 30 }), before);

  expect(rows.map(({ key }) => yOf(places, key))).toEqual([46, 46 + NEXT, 46 + 2 * NEXT]);
});

test("when there is no room at all the chips are pressed together inside of the pane", () => {
  const rows = Array.from({ length: 8 }, (_, index) => row(`${index}`, 10 * index, 1));

  const ys = [...placeChips(rows, pane({ height: 100, lastY: 50 }), NOTHING).values()].map((place) => place.y);

  expect(Math.min(...ys)).toBeGreaterThanOrEqual(10);
  expect(Math.max(...ys)).toBeLessThanOrEqual(90);
});

test("a last price outside of the pane is in nobody's way", () => {
  expect(yOf(placeChips([row("a", 2, 1)], pane({ lastY: -3 }), NOTHING), "a")).toBe(13);
});

test("a last price outside of the pane does not change the order of the chips either", () => {
  const places = placeChips([row("lower", 4, -1), row("upper", -2, 1)], pane({ lastY: -6 }), NOTHING);

  expect(yOf(places, "lower") - yOf(places, "upper")).toBeCloseTo(NEXT, 1);
});

test("the chip in the hand keeps its distance from its line and the others make room", () => {
  const before = placeChips([row("a", 100, 1), row("b", 100, 1)], pane(), NOTHING);

  const after = placeChips([row("a", 100, 1), row("b", 80, 1)], pane({ steady: "b" }), before);

  expect(yOf(after, "b") - 80).toBeCloseTo(yOf(before, "b") - 100, 1);
  expect(yOf(after, "a")).toBeCloseTo(yOf(after, "b") + NEXT, 1);
});

test("the chip in the hand may cover the last price", () => {
  const before = placeChips([row("a", 100, 1)], pane({ lastY: 200 }), NOTHING);

  const after = placeChips([row("a", 190, 1)], pane({ lastY: 200, steady: "a" }), before);

  expect(yOf(after, "a")).toBeCloseTo(201, 0);
});

test("a chip that is let go on the last price moves to the side that is nearer", () => {
  const above = placeChips([row("a", 100, 1)], pane({ lastY: 200 }), NOTHING);
  const inHand = placeChips([row("a", 195, 1)], pane({ lastY: 200, steady: "a" }), above);

  const after = placeChips([row("a", 195, 1)], pane({ lastY: 200 }), inHand);

  expect([yOf(inHand, "a"), yOf(after, "a")]).toEqual([206, 216]);
});

test("a chip that is pulled from the edge comes to its line", () => {
  const before = placeChips([row("a", 900, 1)], pane(), NOTHING);

  expect(yOf(placeChips([row("a", 350, 1)], pane({ steady: "a" }), before), "a")).toBeCloseTo(361, 1);
});

test("a chip under the resting pointer does not run away from the last price", () => {
  const before = placeChips([row("a", 195, 1)], pane({ lastY: 200 }), NOTHING);

  const after = placeChips([row("a", 195, 1)], pane({ lastY: 210, steady: "a" }), before);

  expect(yOf(after, "a")).toBeCloseTo(yOf(before, "a"), 1);
});

test("a chip under the resting pointer does not creep away either, however often the chart is painted", () => {
  const before = placeChips([row("a", 195, 1)], pane({ lastY: 200 }), NOTHING);
  let places = before;

  for (let paint = 0; paint < 1000; paint += 1) places = placeChips([row("a", 195, 1)], pane({ lastY: 210, steady: "a" }), places);

  expect(yOf(places, "a")).toBe(yOf(before, "a"));
});

test("a draft lies on the side away from the market and does not turn around at every tick", () => {
  let places = placeChips([row("d", 180, null)], pane({ lastY: 200 }), NOTHING);
  expect(yOf(places, "d")).toBeCloseTo(169, 1);

  places = placeChips([row("d", 180, null)], pane({ lastY: 160 }), places);
  expect(places.get("d")?.side).toBe(-1);

  places = placeChips([row("d", 180, null)], pane({ lastY: 140 }), places);
  expect(yOf(places, "d")).toBeCloseTo(191, 1);
});

test("without a last price a draft lies above its line", () => {
  expect(yOf(placeChips([row("d", 180, null)], pane(), NOTHING), "d")).toBe(169);
});

test("the chips of a preview find their place around those that are there and move none of them", () => {
  const orders = [row("stop", 300, 1), row("target", 100, -1)];
  const before = placeChips(orders, pane({ lastY: 200 }), NOTHING);

  const after = placeChips([...orders, preview("above", 299, 1), preview("below", 101, -1)], pane({ lastY: 200 }), before);

  expect(after.get("stop")).toEqual(before.get("stop"));
  expect(after.get("target")).toEqual(before.get("target"));
  expect(yOf(after, "above")).toBeCloseTo(311 - NEXT, 1);
  expect(yOf(after, "below")).toBeCloseTo(89 + NEXT, 1);
});

test("the chips of a preview do not cover the last price or each other", () => {
  const rows = [preview("entry", 199, -1), preview("target", 180, -1)];

  const places = placeChips(rows, pane({ lastY: 200 }), NOTHING);

  expect(Math.abs(yOf(places, "entry") - 200)).toBeGreaterThanOrEqual(16);
  expect(Math.abs(yOf(places, "entry") - yOf(places, "target"))).toBeGreaterThanOrEqual(NEXT);
});

test("the farthest price of a preview has the outermost chip", () => {
  const rows = [preview("entry", -30, -1), preview("target", -300, -1)];

  const places = placeChips(rows, pane(), NOTHING);

  expect(places.get("target")).toMatchObject({ y: 10, edge: "up" });
  expect(places.get("entry")).toMatchObject({ y: 10 + NEXT, edge: "up" });
});
