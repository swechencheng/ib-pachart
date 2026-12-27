// @vitest-environment happy-dom
import { type Signal, signal } from "@preact/signals";
import { afterEach, expect, test } from "vitest";
import { showSessions } from "../../src/chart/sessions.ts";
import { type Hours, SessionIndex } from "../../src/data/sessions.ts";
import type { Bar } from "../../src/data/types.ts";
import type { SessionRow } from "../../src/protocol.ts";
import { theme } from "../../src/theme.ts";
import { closes } from "../data/build.ts";
import { at, openScene, prices, type Scene } from "./scene.ts";
import { closeStage, type Stroke } from "./stage.ts";

afterEach(closeStage);

/** Sessions of 60 bars with a break of 12 bars after each; bars 20 to 49 are the regular hours. */
const LENGTH = 72;
const row = (index: number): SessionRow => {
  const first = index * LENGTH;
  return [`day ${index}`, at(first), at(first + 60), at(first + 20), at(first + 50)];
};
const calendar = new SessionIndex(Array.from({ length: 12 }, (_, index) => row(index)));
/** The bars of the first sessions; the last one has only so many. */
function barsOf(sessions: number, last: number, hours: Hours = "all"): readonly Bar[] {
  const inSession = (bar: Bar): boolean => {
    const session = calendar.at(bar.time);
    return session !== null && (hours === "all" || (session.rthOpen <= bar.time && bar.time < session.rthClose));
  };
  return closes(at(0), prices((sessions - 1) * LENGTH + last)).filter(inSession);
}

interface Shown extends Scene {
  readonly hours: Signal<Hours>;
  stop(): void;
}
function open(bars: readonly Bar[], sessions = calendar): Shown {
  const scene = openScene({ isStill: true, size: 500 });
  const hours = signal<Hours>("all");
  scene.store.reset(bars, false);
  const stop = showSessions(scene, { sessions: signal(sessions), hours });
  return { ...scene, hours, stop };
}
function draw(scene: Scene): readonly Stroke[] {
  scene.repaint();
  return scene.stage.frame();
}

interface Area {
  readonly from: number;
  readonly to: number;
}
/** Everything that is as high as the pane: areas are wide, lines are not. */
function drawnIn(strokes: readonly Stroke[], scene: Scene): { areas: Area[]; lines: number[] } {
  const { height, width } = scene.chart.paneSize();
  const inPane = strokes.filter(({ canvas }) => canvas.width === width && canvas.height === height);
  const high = inPane.filter(({ name, args }) => name === "fillRect" && args[1] === 0 && args[3] === height);
  const all = high.map(({ args }) => ({ from: Number(args[0]), to: Number(args[0]) + Number(args[2]) }));
  return {
    areas: all.filter(({ from, to }) => to - from > 1 && to - from < width),
    lines: all.filter(({ from, to }) => to - from === 1).map(({ from }) => from),
  };
}
/** The left edge of the bar at this time. */
function edgeOf(scene: Scene, time: number): number {
  const x = scene.chart.timeScale().timeToCoordinate(time as never);
  return Math.round(Number(x) - scene.chart.timeScale().options().barSpacing / 2);
}

test("the hours outside of the regular ones are lighter, behind everything else", () => {
  const scene = open(barsOf(3, 60));
  scene.chart.timeScale().setVisibleLogicalRange({ from: 55, to: 165 });
  scene.settle();

  const strokes = draw(scene);

  const { areas } = drawnIn(strokes, scene);
  expect(areas).toEqual([
    { from: 0, to: edgeOf(scene, at(72 + 20)) },
    { from: edgeOf(scene, at(72 + 50)), to: edgeOf(scene, at(144 + 20)) },
  ]);
  const area = strokes.findIndex(({ name, args }) => name === "fillRect" && args[0] === areas[0]?.from && args[2] === areas[0]?.to);
  const candle = strokes.findIndex(({ name, fill }) => name === "fillRect" && [theme.up, theme.down].some((own) => own === fill));
  expect(area).toBeLessThan(candle);
});

test("a hairline stands at the open of each session", () => {
  const scene = open(barsOf(3, 60));
  scene.chart.timeScale().setVisibleLogicalRange({ from: 55, to: 135 });
  scene.settle();

  expect(drawnIn(draw(scene), scene).lines).toEqual([edgeOf(scene, at(72)), edgeOf(scene, at(144))]);
});

test("before the stock market opens the lighter part ends where its first bar will be", () => {
  const scene = open(barsOf(3, 15));
  scene.settle();

  const { areas } = drawnIn(draw(scene), scene);

  const last = at(144 + 14);
  const spacing = scene.chart.timeScale().options().barSpacing;
  expect(areas.at(-1)?.to).toBe(Math.round(edgeOf(scene, last) + 6 * spacing));
});

test("after the regular hours the lighter part ends with the session", () => {
  const scene = open(barsOf(3, 57));
  scene.settle();

  const { areas } = drawnIn(draw(scene), scene);

  const last = at(144 + 56);
  const spacing = scene.chart.timeScale().options().barSpacing;
  expect(areas.at(-1)).toEqual({ from: edgeOf(scene, at(144 + 50)), to: Math.round(edgeOf(scene, last) + 4 * spacing) });
});

test("a chart of the regular hours has only the hairlines", () => {
  const scene = open(barsOf(3, 50, "regular"));
  scene.hours.value = "regular";
  scene.settle();

  const { areas, lines } = drawnIn(draw(scene), scene);

  expect(areas).toHaveLength(0);
  expect(lines).toEqual([edgeOf(scene, at(72 + 20)), edgeOf(scene, at(144 + 20))].filter((x) => x >= 0));
});

/** The server gives such a day two zeros as its regular hours. */
const holiday = (first: number): SessionRow => ["holiday", at(first), at(first + 60), 0, 0];

test("a day without regular hours is lighter from its open to its close", () => {
  const scene = open(barsOf(3, 60), new SessionIndex([row(0), row(1), holiday(144)]));
  scene.chart.timeScale().setVisibleLogicalRange({ from: 95, to: 185 });
  scene.settle();

  const { areas } = drawnIn(draw(scene), scene);

  const { barSpacing } = scene.chart.timeScale().options();
  expect(areas.at(-1)).toEqual({ from: edgeOf(scene, at(72 + 50)), to: Math.round(edgeOf(scene, at(203)) + barSpacing) });
});

test("a day without regular hours changes nothing on the days around it", () => {
  const scene = open(barsOf(3, 60), new SessionIndex([row(0), holiday(72), row(2)]));
  scene.chart.timeScale().setVisibleLogicalRange({ from: 10, to: 165 });
  scene.settle();

  const { areas } = drawnIn(draw(scene), scene);

  expect(areas).toEqual([
    { from: 0, to: edgeOf(scene, at(20)) },
    { from: edgeOf(scene, at(50)), to: edgeOf(scene, at(144 + 20)) },
  ]);
});

test("an empty chart and one without a calendar have nothing to show", () => {
  const empty = open([]);
  expect(drawnIn(draw(empty), empty)).toEqual({ areas: [], lines: [] });

  const unknown = open(barsOf(3, 60), SessionIndex.empty);
  expect(drawnIn(draw(unknown), unknown)).toEqual({ areas: [], lines: [] });
});

test("bars from before the calendar begins are left alone", () => {
  const scene = open(barsOf(3, 60), new SessionIndex([row(2)]));
  scene.chart.timeScale().setVisibleLogicalRange({ from: 55, to: 165 });
  scene.settle();

  const { areas, lines } = drawnIn(draw(scene), scene);

  expect(areas).toEqual([{ from: edgeOf(scene, at(144)), to: edgeOf(scene, at(144 + 20)) }]);
  expect(lines).toEqual([edgeOf(scene, at(144))]);
});

test("after the end there is nothing left", () => {
  const scene = open(barsOf(3, 60));
  scene.stop();

  expect(drawnIn(draw(scene), scene)).toEqual({ areas: [], lines: [] });
});
