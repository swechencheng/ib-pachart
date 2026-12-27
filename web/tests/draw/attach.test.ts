// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { attachDrawings } from "../../src/draw/attach.ts";
import { writeDocument } from "../../src/draw/document.ts";
import type { Drawing } from "../../src/draw/drawing.ts";
import type * as State from "../../src/state.ts";
import type * as Page from "../fake_page.ts";
import { react } from "../ui/render.ts";
import { paintOf } from "./canvas.ts";
import { barsFrom, createFakeChart, type FakeChart } from "./fake_chart.ts";
import { type FakeServer, offline, startServer } from "./fake_server.ts";
import { click, drag, press } from "./pointer.ts";
import { at, drawingOf, line, TEN } from "./samples.ts";

let attach: typeof attachDrawings;
let state: typeof State;
let page: typeof Page;
let server: FakeServer;
let chart: FakeChart;
let stops: (() => void)[] = [];

beforeEach(async () => {
  vi.useFakeTimers();
  vi.resetModules(); // the drawings of a page live as long as the page
  localStorage.clear();
  sessionStorage.clear();
  server = startServer("202703");
  state = await import("../../src/state.ts");
  page = await import("../fake_page.ts");
  ({ attachDrawings: attach } = await import("../../src/draw/attach.ts"));
  const { listenToKeys } = await import("../../src/keys.ts");
  page.openPage();
  chart = createFakeChart(barsFrom(TEN, 40));
  stops = [listenToKeys(window)];
});

afterEach(() => {
  for (const stop of stops) stop();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const pass = (ms: number): Promise<unknown> => vi.advanceTimersByTimeAsync(ms);
const save = (family: string, ...drawings: readonly Drawing[]): void =>
  void server.saved.set(family, writeDocument("202703", drawings, 0.25));
const watch = (symbol: string, family: string, month = "202703"): void =>
  react(() => {
    const { MES, CONTRACT } = page;
    state.market.value = { symbol, instrument: { ...MES, symbol, family }, contract: { ...CONTRACT, month }, roll: null };
  });
const key = (code: string, more: KeyboardEventInit = {}): void =>
  react(() => void document.body.dispatchEvent(new KeyboardEvent("keydown", { code, bubbles: true, cancelable: true, ...more })));
const strokes = (): number => paintOf(chart).filter(({ kind }) => kind === "stroke").length;
const tools = (): Element | null => chart.root.querySelector(".tools");
const y = (ticks: number): number => chart.yOf(ticks) ?? 0;
const x = (index: number): number => chart.chart.timeScale().logicalToCoordinate(index as never) ?? 0;

/** With what the server has. Returns what takes the drawings from the chart again. */
async function start(): Promise<() => void> {
  let stop = (): void => undefined;
  react(() => {
    stop = attach(chart);
  });
  stops = [...stops, () => react(stop)];
  await pass(0);
  return () => react(stop);
}

/** With the keys and the mouse, as the trader does it. */
function drawLine(index: number): void {
  key("KeyT", { altKey: true });
  react(() => {
    click(chart, x(index), y(27_600));
    click(chart, x(index + 4), y(27_620));
  });
}

test("the drawings of the index are there, with the tools", async () => {
  save("ES", line("one"));

  await start();

  expect(strokes()).toBe(1);
  expect(tools()).not.toBeNull();
  expect(server.log).toEqual(["GET ES"]);
});

test("a line drawn with the keyboard and the mouse is saved", async () => {
  await start();

  drawLine(5);
  await pass(400);

  expect(state.activeTool.value).toBeNull();
  expect(server.saved.get("ES")?.drawings).toMatchObject([{ kind: "trend-line", points: [[at(5, 0).time, 6900], [at(9, 0).time, 6905]] }]);
});

test("ES and MES have the same drawings: nothing is loaded and nothing moves", async () => {
  save("ES", line("one"));
  await start();
  drawLine(5);
  await pass(400);
  const before = tools();

  watch("ES", "ES");
  await pass(1000);

  expect(server.log).toEqual(["GET ES", "PUT ES"]);
  expect(tools()).toBe(before);
  key("KeyZ", { key: "z", metaKey: true });
  await pass(400);
  expect(server.saved.get("ES")?.drawings).toHaveLength(1);
});

test("another index has its own drawings, and a change goes where it belongs", async () => {
  save("NQ", line("one"), line("two"), line("three"));
  await start();
  drawLine(5);

  watch("MNQ", "NQ");
  await pass(400);

  expect(strokes()).toBe(3);
  expect(server.saved.get("ES")?.drawings).toHaveLength(1);
  expect(server.saved.get("NQ")?.drawings).toHaveLength(3);
});

test("an answer that comes after the trader has gone on is not shown", async () => {
  save("ES", line("one"));
  server.hold();
  await start();

  watch("MNQ", "NQ");
  server.release();
  await pass(0);

  expect(strokes()).toBe(0);
  watch("MES", "ES");
  await pass(0);
  expect(strokes()).toBe(1);
});

test("a switch in the middle of a drag leaves the chart free and the line where it was", async () => {
  save("ES", line("one"));
  await start();
  react(() => click(chart, x(6), y(27_650)));
  press(chart, x(6), y(27_650));
  drag(chart, x(7), y(27_680));
  expect(chart.isFree()).toBe(false);

  watch("MNQ", "NQ");
  await pass(400);

  expect([chart.isFree(), chart.isScaleHeld()]).toEqual([true, false]);
  expect(server.log).not.toContain("PUT ES");
});

test("a text that is being written when the trader switches is kept", async () => {
  await start();
  key("KeyX", { altKey: true });
  react(() => click(chart, x(5), y(27_640)));
  const field = chart.root.querySelector("textarea");
  if (field !== null) field.value = "wedge";

  watch("MNQ", "NQ");
  await pass(400);

  expect(server.saved.get("ES")?.drawings).toMatchObject([{ kind: "text", text: "wedge" }]);
  expect(chart.root.querySelector("textarea")).toBeNull();
});

test("after a roll the drawings move with the prices", async () => {
  save("ES", line("one", 27_640));
  await start();
  server.month = "202706";
  server.spreads.set("202703", 200);

  watch("MES", "ES", "202706");
  await pass(400);

  expect(server.log).toEqual(["GET ES", "GET ES", "PUT ES"]);
  expect(server.saved.get("ES")).toMatchObject({ month: "202706", drawings: [{ points: [[TEN, 6960], [expect.any(Number), 6965]] }] });
});

test("another page may have drawn while this one was out of sight or without a server", async () => {
  await start();

  save("ES", line("one"));
  document.dispatchEvent(new Event("visibilitychange"));
  await pass(0);
  expect(strokes()).toBe(1);

  state.connection.value = "lost";
  save("ES", line("one"), line("two"));
  await pass(5000);
  expect(strokes()).toBe(1);
  state.connection.value = "live";
  await pass(0);
  expect(strokes()).toBe(2);
});

test("nor does a window have to go out of sight when another one beside it draws", async () => {
  await start();
  save("ES", line("one"));

  window.dispatchEvent(new Event("focus"));
  await pass(0);

  expect(strokes()).toBe(1);
});

test("the trader can draw before the server has answered", async () => {
  save("ES", line("one"));
  server.fail = offline;
  await start();
  drawLine(5);
  expect(strokes()).toBeGreaterThan(0);

  server.fail = null;
  await pass(5000);

  expect(server.saved.get("ES")?.drawings).toHaveLength(2);
});

test("afterwards nothing is left of it on the chart, and the last change is still saved", async () => {
  save("ES", drawingOf("text", [at(3, 27_640)], { text: "old" }));
  const stop = await start();
  drawLine(5);
  key("KeyY", { altKey: true });

  stop();
  await pass(400);

  expect(chart.root.children).toHaveLength(1);
  expect(chart.primitives).toEqual([]);
  expect(chart.isFree()).toBe(true);
  expect(state.activeTool.value).toBeNull();
  key("KeyT", { altKey: true });
  expect(state.activeTool.value).toBeNull();
  expect(server.saved.get("ES")?.drawings).toHaveLength(2);
});

test("the wheel over the tools still moves the chart", async () => {
  await start();
  const seen: number[] = [];
  chart.chart.chartElement().addEventListener("wheel", (event) => {
    seen.push(event.deltaY);
    event.preventDefault();
  });

  const isFree = tools()?.dispatchEvent(new WheelEvent("wheel", { deltaY: 30, bubbles: true, cancelable: true }));

  expect(seen).toEqual([30]);
  expect(isFree).toBe(false); // the page itself does not zoom
});
