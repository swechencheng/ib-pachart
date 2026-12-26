// @vitest-environment happy-dom
import type { SceneItem } from "lightweight-charts-drawing";
import { expect, test } from "vitest";
import { positionLabels } from "../../src/draw/position_labels.ts";
import { theme } from "../../src/theme.ts";
import { at, drawingOf } from "./samples.ts";

const GRID = { tickSize: 0.25, decimals: 2 };
const points = [at(2, 27_640), at(20, 27_640)];
const LONG = drawingOf("long-position", points, { exits: { stop: 19, target: 38 } });
const SHORT = drawingOf("short-position", points, { exits: { stop: 30, target: 46 } });
/** A box of 200 px, the prices of a long: the target lies above. */
const PLACE = { left: 100, right: 300, yEntry: 200, yStop: 240, yTarget: 120, paneWidth: 800 };
const FLIPPED = { ...PLACE, yStop: 120, yTarget: 240 };

type Text = Extract<SceneItem, { t: "text" }>;
type Backdrop = Extract<SceneItem, { t: "rect" }>;

function labelsOf(scene: readonly SceneItem[]): readonly { readonly text: Text; readonly backdrop: Backdrop }[] {
  return scene.map((item) => {
    if (item.t !== "group") throw new Error("a label is a group");
    const [backdrop, text] = item.items;
    if (backdrop?.t !== "rect" || text?.t !== "text") throw new Error("a label is a text on a ground");
    return { text, backdrop };
  });
}

test("a planned trade says entry, stop and target, the points between them and the ratio", () => {
  const [target, entry, stop] = labelsOf(positionLabels(LONG, PLACE, GRID));

  expect(target?.text).toMatchObject({ text: "6919.50  +9.50", fill: theme.target });
  expect(entry?.text).toMatchObject({ text: "6910.00  2R", fill: theme.ink });
  expect(stop?.text).toMatchObject({ text: "6905.25  \u22124.75", fill: theme.stop });
});

test("the target of a short lies below its entry and is a gain too", () => {
  const [target, entry, stop] = labelsOf(positionLabels(SHORT, FLIPPED, GRID));

  expect(target?.text.text).toBe("6898.50  +11.50");
  expect(entry?.text.text).toBe("6910.00  1.53R");
  expect(stop?.text.text).toBe("6917.50  \u22127.50");
});

test("the numbers of stop and target stand outside of the box, away from the candles between them", () => {
  const long = labelsOf(positionLabels(LONG, PLACE, GRID));
  const short = labelsOf(positionLabels(SHORT, FLIPPED, GRID));

  expect(long[0]?.text.y).toBeLessThan(PLACE.yTarget);
  expect(long[2]?.text.y).toBeGreaterThan(PLACE.yStop);
  expect(short[0]?.text.y).toBeGreaterThan(FLIPPED.yTarget);
  expect(short[2]?.text.y).toBeLessThan(FLIPPED.yStop);
});

test("the entry stands to the right of the box, on its line", () => {
  const [, entry] = labelsOf(positionLabels(LONG, PLACE, GRID));

  expect(entry?.text).toMatchObject({ y: PLACE.yEntry, anchor: "start" });
  expect(entry?.text.x).toBeGreaterThan(PLACE.right);
});

test("without room to the right the entry moves into the box, above its line", () => {
  const [, entry] = labelsOf(positionLabels(LONG, { ...PLACE, right: 790 }, GRID));
  const { x = 0, w = 0, y = 0, h = 0 } = entry?.backdrop ?? {};

  expect(x + w).toBeLessThanOrEqual(790);
  expect(y + h).toBeLessThanOrEqual(PLACE.yEntry);
});

test("a box that goes on beyond the pane keeps its entry in sight", () => {
  const [, entry] = labelsOf(positionLabels(LONG, { ...PLACE, right: 2000 }, GRID));
  const { x = 0, w = 0 } = entry?.backdrop ?? {};

  expect(x + w).toBeLessThanOrEqual(PLACE.paneWidth);
});

test("each label covers what lies below it and takes no press", () => {
  const scene = positionLabels(LONG, PLACE, GRID);

  for (const item of scene) expect(item).toMatchObject({ t: "group", inert: true });
  for (const { text, backdrop } of labelsOf(scene)) {
    expect(backdrop.w).toBeGreaterThan(text.text.length * 4);
    expect(backdrop.fill).toBe(theme.ground);
  }
});

test("only positions have such labels", () => {
  expect(positionLabels(drawingOf("trend-line", points), PLACE, GRID)).toEqual([]);
});
