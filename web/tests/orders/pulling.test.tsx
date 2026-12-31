// @vitest-environment happy-dom
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import * as state from "../../src/state.ts";
import { group, leg, longTrade, openGroup, tradeOf } from "./build.ts";
import type { FakeChart } from "./fake_chart.ts";
import { createHand, type Hand } from "./hand.ts";
import { openStage, type Stage, STOP, TICK } from "./stage.tsx";

let stage: Stage;
let chart: FakeChart;
let mouse: Hand;

beforeEach(() => {
  stage = openStage();
  ({ chart, mouse } = stage);
});
afterEach(() => stage.close());

const priceOf = (key: string): number | undefined => stage.rowOf(key)?.price;
const stateOf = (key: string): string | undefined => stage.rowOf(key)?.state;
const pressKey = (key: string): KeyboardEvent => {
  const event = new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true });
  document.body.dispatchEvent(event);
  return event;
};

describe("pulling a line with the mouse", () => {
  test("it keeps its distance from the pointer and goes from tick to tick", async () => {
    mouse.down(chart.element, 300, STOP + 3);
    mouse.move(300, STOP + 3 - 5 * TICK, chart.element);
    expect(priceOf("stop-12")).toBe(27619);
    mouse.move(300, STOP + 3 - 6 * TICK - 1, chart.element);
    expect(priceOf("stop-12")).toBe(27620);
    mouse.up(chart.element);

    expect(await stage.sent()).toEqual([27620]);
    expect(stage.presses()).toBe(0);
  });

  test("the line of the hand stays the strong one, whatever it passes", () => {
    mouse.down(chart.element, 300, STOP);
    mouse.move(300, 240, chart.element);

    expect(stage.pointer.strong.value).toBe("stop-12");
    expect(chart.root.dataset["pull"]).toBe("active");
  });

  test("of two lines the nearer one is taken", () => {
    state.trade.value = tradeOf([group("o", [leg(12, "stop", 27614), leg(13, "stop", 27616, { side: 1 })])]);

    mouse.down(chart.element, 300, STOP - 5);
    mouse.move(300, STOP - 5 + 2 * TICK, chart.element);

    expect(stateOf("stop-13")).not.toBe("calm");
    expect(stateOf("stop-12")).toBe("calm");
  });

  test("of an order and a draft at one price the draft is taken: with it nothing can go wrong", () => {
    state.draftPrice.value = 27614;

    mouse.down(chart.element, 300, STOP);
    mouse.move(300, STOP - 2 * TICK, chart.element);

    expect(state.draftPrice.value).toBe(27616);
    expect(stateOf("stop-12")).toBe("calm");
  });

  const waiting = group("w", [leg(1, "entry", 27648), leg(3, "stop", 27614, { status: "held" })], { open: 0 });
  const open = group("o", [leg(12, "stop", 27614)]);

  test.each([
    ["older", [waiting, open]],
    ["newer", [open, waiting]],
  ])("the stop of the position is taken, not the one of a waiting entry at the same price: the %s one waits", (_, groups) => {
    state.trade.value = longTrade({ groups });

    mouse.down(chart.element, 300, STOP);
    mouse.move(300, STOP - 2 * TICK, chart.element);

    expect(priceOf("stop-12")).toBe(27616);
    expect(stateOf("stop-3")).toBe("calm");
  });

  test("of a stop and the entry that reverses the position there the entry is taken, the server moves the stop along", () => {
    state.trade.value = longTrade({ groups: [open, group("r", [leg(21, "entry", 27614, { side: -1 })], { side: -1, open: 0 })] });

    mouse.down(chart.element, 300, STOP);
    mouse.move(300, STOP - 2 * TICK, chart.element);

    expect(priceOf("entry-21")).toBe(27616);
    expect(stateOf("stop-12")).toBe("calm");
  });

  test("a line on its way to another price is pulled from where it was grabbed", () => {
    state.trade.value = longTrade({ groups: [group("o", [leg(12, "stop", 27614, { asked: 27624 })])] });

    mouse.down(chart.element, 300, STOP - 10 * TICK);
    mouse.move(300, STOP - 9 * TICK, chart.element);

    expect(priceOf("stop-12")).toBe(27623);
  });

  test("the line falls out of the hand when the account changes: the other one can have an order with the same number", async () => {
    mouse.down(chart.element, 300, STOP);
    mouse.move(300, STOP - 5 * TICK, chart.element);

    state.trade.value = longTrade({ account: "real" });
    expect(priceOf("stop-12")).toBe(27614);
    mouse.move(300, STOP - 6 * TICK, chart.element);
    mouse.up(chart.element);

    expect(await stage.sent()).toEqual([]);
    expect(chart.isScaleHeld()).toBe(false);
  });

  test("the scale stands still until the line is let go", () => {
    mouse.down(chart.element, 300, STOP);
    expect(chart.isScaleHeld()).toBe(true);
    mouse.move(300, 320, chart.element);
    mouse.up(chart.element);
    expect(chart.isScaleHeld()).toBe(false);
  });

  test("it cannot be pulled out of sight", () => {
    mouse.down(chart.element, 300, STOP);

    mouse.move(300, 900, chart.element);
    expect(priceOf("stop-12")).toBe(27600);

    mouse.move(300, -300, chart.element);
    expect(priceOf("stop-12")).toBe(27700);
  });

  test.each([27_700.4, 27_700.6])("it stays visible when the edge lies between two ticks: %s", (top) => {
    chart.setTop(top);
    mouse.down(chart.element, 300, STOP + 2);

    mouse.move(300, -300, chart.element);
    expect(priceOf("stop-12")).toBe(27700);
    mouse.move(300, 900, chart.element);
    expect(priceOf("stop-12")).toBe(27601);
  });

  test("nothing is told anew while the pointer stays within a tick", () => {
    mouse.down(chart.element, 300, STOP);
    mouse.move(300, STOP - 5 * TICK, chart.element);
    const before = stage.rowOf("stop-12");

    mouse.move(300, STOP - 5 * TICK - 1, chart.element);

    expect(stage.rowOf("stop-12")).toBe(before);
  });

  test("the crosshair gives way, or its label would hide the new price on the axis", () => {
    const clear = vi.spyOn(chart.chart, "clearCrosshairPosition");

    mouse.down(chart.element, 300, STOP);

    expect(clear).toHaveBeenCalledOnce();
  });

  test("nothing happens on an empty chart", () => {
    chart.setBars([]);

    mouse.down(chart.element, 300, STOP);
    mouse.move(300, 300, chart.element);

    expect(stage.presses()).toBe(1);
    expect(stateOf("stop-12")).toBe("calm");
  });
});

describe("pulling a chip", () => {
  test("moves its line by as much as the pointer, wherever the chip lies", async () => {
    mouse.down(stage.chipOf("target-11"), 700, 60);
    mouse.move(700, 60 + 4 * TICK, stage.chipOf("target-11"));
    mouse.up(stage.chipOf("target-11"));

    expect(await stage.sent()).toEqual([27667]);
  });

  test("a line below the visible prices is brought back from its chip at the edge", () => {
    chart.setTop(27_750); // the stop is 144 px below the pane now
    mouse.down(stage.chipOf("stop-12"), 700, 390);

    mouse.move(700, 390 - 10 * TICK, stage.chipOf("stop-12"));
    expect(priceOf("stop-12")).toBe(27624);

    mouse.move(700, 900, stage.chipOf("stop-12"));
    expect(priceOf("stop-12")).toBe(27614);
  });

  test("a press on its key is not a drag", async () => {
    const key = stage.chipOf("target-11").querySelector("button");
    if (key === null) throw new Error("no key");

    mouse.down(key, 720, 110);
    mouse.move(720, 150, key);
    mouse.up(key);

    expect(await stage.sent()).toEqual(["cancel"]);
    expect(priceOf("target-11")).toBe(27671);
  });

  test("works with a finger, while the line does not: that is where the chart is scrolled", async () => {
    const finger = createHand({ pointerType: "touch" });

    finger.down(chart.element, 300, STOP);
    finger.move(300, STOP - 40, chart.element);
    finger.up(chart.element);
    expect(stateOf("stop-12")).toBe("calm");
    expect(stage.presses()).toBe(1);

    finger.down(stage.chipOf("stop-12"), 700, 356);
    finger.move(700, 356 - 10 * TICK, stage.chipOf("stop-12"));
    finger.up(stage.chipOf("stop-12"));
    expect(await stage.sent()).toEqual([27624]);
  });
});

describe("where the mouse is after a drag", () => {
  beforeEach(() => {
    state.draftPrice.value = 27650; // y = 200, no other line is near
    mouse.move(300, 200, chart.element);
    mouse.down(chart.element, 300, 200);
    mouse.move(300, 200 + 6 * TICK, chart.element);
  });

  test("on the line it has let go, not where it took it", () => {
    mouse.up(chart.element);

    expect(stage.pointer.strong.value).toBe("draft");
    expect(stage.pointer.plusY.value).toBeNull();
  });

  test("nowhere after Escape, until the button is up", () => {
    pressKey("Escape");
    expect(stage.pointer.strong.value).toBeNull();
    expect(stage.pointer.plusY.value).toBeNull();

    mouse.up(chart.element);
    expect(stage.pointer.plusY.value).toBe(200 + 6 * TICK);
  });

  test("below the pointer, also when the browser reports the element that has kept it", () => {
    const below = vi.fn(() => chart.element);
    document.elementFromPoint = below;

    mouse.up(chart.root);

    expect(below).toHaveBeenCalledExactlyOnceWith(300, 200 + 6 * TICK);
    expect(stage.pointer.strong.value).toBe("draft");
  });
});

test("Escape takes the prices the trader was choosing off the chart, and is no use without them", () => {
  state.draftPrice.value = 27600;
  state.draftPair.value = { upper: 27650, lower: 27610 };

  expect(pressKey("Enter").defaultPrevented).toBe(false);
  expect(pressKey("Escape").defaultPrevented).toBe(true);

  expect([state.draftPrice.value, state.draftPair.value]).toEqual([null, null]);
  expect(pressKey("Escape").defaultPrevented).toBe(false);
});

describe("a drag ends early", () => {
  beforeEach(() => {
    mouse.down(chart.element, 300, STOP);
    mouse.move(300, STOP - 6 * TICK, chart.element);
    expect(stateOf("stop-12")).toBe("hand");
  });

  test("with Escape, which is used up by it", async () => {
    expect(pressKey("Escape").defaultPrevented).toBe(true);
    mouse.up(chart.element);

    expect(stateOf("stop-12")).toBe("calm");
    expect(await stage.sent()).toEqual([]);
    expect(pressKey("Escape").defaultPrevented).toBe(false);
  });

  test("not with another key", () => {
    pressKey("Enter");

    expect(stateOf("stop-12")).toBe("hand");
  });

  test.each([
    ["the order is filled", () => void (state.trade.value = tradeOf([]))],
    ["the order is cancelled", () => void (state.trade.value = tradeOf([group("o", [leg(12, "stop", 27614, { status: "cancelling" })])]))],
    ["the position is being closed", () => void (state.trade.value = longTrade({ groups: [{ ...openGroup(), isClosing: true }] }))],
    ["the connection is lost", () => void (state.connection.value = "lost")],
    ["a drawing tool is chosen", () => void (state.activeTool.value = "line")],
    ["the panel of a phone is put away", () => void (state.layout.value = "phone")],
    ["the chart shows another contract", () => void (state.market.value = null)],
  ])("when %s", async (_, happens) => {
    happens();
    expect(chart.isScaleHeld()).toBe(false);
    expect(stage.pointer.strong.value).toBeNull();
    mouse.move(300, STOP - 8 * TICK, chart.element);
    mouse.up(chart.element);

    expect(await stage.sent()).toEqual([]);
    expect(stateOf("stop-12")).not.toBe("hand");
  });
});
