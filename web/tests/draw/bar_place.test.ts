import type { Scene, SceneItem } from "lightweight-charts-drawing";
import { expect, test } from "vitest";
import { barPlace } from "../../src/draw/bar_place.ts";

const PANE = { width: 1000, height: 600 };
const BAR = { width: 300, height: 32 };

const stroke = (ax: number, ay: number, bx: number, by: number): SceneItem => ({
  t: "line",
  a: { x: ax, y: ay },
  b: { x: bx, y: by },
});
const box = (x: number, y: number, w: number, h: number): SceneItem => ({ t: "rect", x, y, w, h });
const place = (scene: Scene, pressX = 500, right = 4) => barPlace(scene, { bar: BAR, pane: PANE, pressX, right });

test("a small drawing has the bar centred above it", () => {
  expect(place([box(400, 300, 100, 50)])).toEqual({ x: 300, y: 300 - 14 - 32 });
});

test("without room above it goes below", () => {
  expect(place([box(400, 60, 100, 50)])).toEqual({ x: 300, y: 110 + 14 });
});

test("a drawing that fills the pane has it at the top", () => {
  expect(place([box(100, 10, 800, 580)])).toEqual({ x: 350, y: 30 });
});

test("at a long drawing it stands where the trader pressed", () => {
  const level = stroke(0, 400, 1000, 400);

  expect(place([level], 300)?.x).toBe(150);
  expect(place([level], 700)?.x).toBe(550);
});

test("it keeps clear of the tool bar and of the price axis", () => {
  const level = stroke(0, 400, 1000, 400);

  expect(place([level], 0)?.x).toBe(52);
  expect(place([level], 1000)?.x).toBe(696);
  expect(place([box(20, 300, 10, 10)])?.x).toBe(52);
});

test("it leaves the room that others need at the right edge", () => {
  expect(place([box(900, 300, 50, 50)], 500, 160)?.x).toBe(540);
  expect(place([stroke(0, 400, 1000, 400)], 1000, 160)?.x).toBe(540);
});

test("at a steep line it is near the place of the press, not above the far end", () => {
  const rising = stroke(0, 600, 1000, 100);

  const { x, y } = place([rising], 400) ?? { x: 0, y: 0 };

  // Over the bar the line runs from 475 to 325.
  expect(x).toBe(250);
  expect(y).toBeCloseTo(325 - 14 - 32);
});

test("only what can be seen of a drawing counts", () => {
  const ray = stroke(700, 500, 3000, 900);

  const { x, y } = place([ray], 990) ?? { x: 0, y: 0 };

  expect(x).toBe(696);
  expect(y).toBe(500 - 14 - 32);
});

test("a drawing outside of the pane has no bar", () => {
  expect(place([stroke(-200, 100, -10, 300)])).toBeNull();
  expect(place([box(400, 700, 100, 50)])).toBeNull();
  expect(place([])).toBeNull();
});

test("handles, areas and labels in groups are kept clear too", () => {
  const handle: SceneItem = { t: "circle", cx: 450, cy: 200, r: 5 };
  const area: SceneItem = { t: "polygon", pts: [{ x: 400, y: 300 }, { x: 500, y: 250 }, { x: 500, y: 320 }] };
  const label: SceneItem = { t: "group", items: [box(420, 150, 60, 16), { t: "text", x: 420, y: 158, text: "2R", size: 12 }] };

  expect(place([handle])?.y).toBe(195 - 14 - 32);
  expect(place([area])?.y).toBe(250 - 14 - 32);
  expect(place([area, handle, label])?.y).toBe(150 - 14 - 32);
});
