import type { Scene, SceneItem } from "lightweight-charts-drawing";
import { expect, test } from "vitest";
import { dress } from "../../src/draw/dress.ts";
import { theme } from "../../src/theme.ts";

const PLAIN = { isSelected: false, hoveredHandle: -1, pixelRatio: 2 };
const handles = (squares: readonly number[] = []): Scene => [
  { t: "anchors", pts: [{ x: 10, y: 20 }, { x: 60, y: 20 }], squares },
];
const line = (a: [number, number], b: [number, number], strokeWidth: number): SceneItem => ({
  t: "line",
  a: { x: a[0], y: a[1] },
  b: { x: b[0], y: b[1] },
  stroke: "#ffffff",
  strokeWidth,
});

test("handles are rings in the colours of the page, squares move along one direction only", () => {
  const [round, square] = dress(handles([1]), PLAIN);

  expect(round).toMatchObject({ t: "circle", cx: 10, cy: 20, fill: theme.ground, stroke: theme.ink });
  expect(square).toMatchObject({ t: "rect", fill: theme.ground, stroke: theme.ink });
});

test("the handle under the pointer is filled, those of a selected drawing are stronger", () => {
  const [first, second] = dress(handles(), { ...PLAIN, isSelected: true, hoveredHandle: 1 });

  expect(first).toMatchObject({ fill: theme.ground, strokeWidth: 2 });
  expect(second).toMatchObject({ fill: theme.ink, strokeWidth: 2 });
});

test("the frame around a chosen text is not blue like an entry", () => {
  const scene: Scene = [
    { t: "path", d: "M 0 0", fill: "#2962ff" },
    { t: "path", d: "M 0 0", fill: "rgba(41, 98, 255, 0.4)" },
    { t: "path", d: "M 0 0", fill: "#123456" },
  ];

  expect(dress(scene, PLAIN).map((item) => (item.t === "path" ? item.fill : null))).toEqual([
    theme.inkSoft,
    theme.inkFaint,
    "#123456",
  ]);
});

test.each([
  ["1 px on a fine screen covers two rows", 1, 2, 100.3, 100.5],
  ["1 px on a coarse screen covers one row", 1, 1, 100.3, 100.5],
  ["2 px on a coarse screen cover two rows", 2, 1, 100.3, 100],
  ["1 px on a screen between them covers one row", 1, 1.5, 100.3, 100.3333],
])("a level line of %s", (_what, width, pixelRatio, y, expected) => {
  const [item] = dress([line([0, y], [50, y], width)], { ...PLAIN, pixelRatio });
  const row = item?.t === "line" ? item.a.y : Number.NaN;

  expect(row).toBeCloseTo(expected, 3);
});

test("an upright line stands on whole pixels too, a slanted one stays where it is", () => {
  const [upright, slanted] = dress([line([30.2, 0], [30.2, 90], 1), line([0.3, 0.3], [30.2, 90.7], 1)], {
    ...PLAIN,
    pixelRatio: 1,
  });

  expect(upright).toMatchObject({ a: { x: 30.5, y: 0 }, b: { x: 30.5, y: 90 } });
  expect(slanted).toEqual(line([0.3, 0.3], [30.2, 90.7], 1));
});

test("the edges of a filled box lie on whole pixels, also inside of a group", () => {
  const box: SceneItem = { t: "rect", x: 10.3, y: 20.4, w: 30.4, h: 9.9, fill: "#ffffff" };
  const [group] = dress([{ t: "group", items: [box] }], { ...PLAIN, pixelRatio: 1 });

  expect(group).toMatchObject({ t: "group", items: [{ t: "rect", x: 10, y: 20, w: 31, h: 10 }] });
});

test("the border of a box is as sharp as a line", () => {
  const box: SceneItem = { t: "rect", x: 10.3, y: 20.4, w: 30.4, h: 9.9, fill: "none", stroke: "#ffffff", strokeWidth: 1 };

  expect(dress([box], { ...PLAIN, pixelRatio: 1 })[0]).toMatchObject({ x: 10.5, y: 20.5, w: 30, h: 10 });
});
