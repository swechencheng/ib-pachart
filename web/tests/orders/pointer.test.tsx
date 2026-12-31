// @vitest-environment happy-dom
import { afterEach, beforeEach, describe, expect, test } from "vitest";
import type { PlacedMark } from "../../src/orders/fill_painter.ts";
import { isPriceTicketOpen } from "../../src/settings.ts";
import * as state from "../../src/state.ts";
import { group, leg, longTrade, tradeOf } from "./build.ts";
import { type FakeChart, PANE } from "./fake_chart.ts";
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

describe("a mouse over the chart", () => {
  test.each([STOP - 5, STOP, STOP + 5])("finds the line that is not farther away than five pixels: %s", (y) => {
    mouse.move(300, y, chart.element);

    expect(stage.pointer.strong.value).toBe("stop-12");
    expect(chart.root.dataset["pull"]).toBe("possible");
  });

  test("finds nothing beside the lines", () => {
    mouse.move(300, STOP - 6, chart.element);

    expect(stage.pointer.strong.value).toBeNull();
    expect(chart.root.dataset["pull"]).toBeUndefined();
  });

  test("does not find the position, which nobody can pull", () => {
    mouse.move(300, 268, chart.element);

    expect(stage.pointer.strong.value).toBeNull();
  });

  test("finds the line of a chip, wherever the chip lies", () => {
    mouse.move(700, 60, stage.chipOf("target-11"));

    expect(stage.pointer.strong.value).toBe("target-11");
  });

  test("a line that cannot be pulled now is shown from its chip, but offers nothing", () => {
    state.trade.value = tradeOf([group("o", [leg(12, "stop", 27614, { status: "cancelling" })])]);

    mouse.move(700, 350, stage.chipOf("stop-12"));

    expect(stage.pointer.strong.value).toBe("stop-12");
    expect(chart.root.dataset["pull"]).toBeUndefined();
  });

  test("forgets the line when it leaves", () => {
    mouse.move(300, STOP, chart.element);

    chart.root.dispatchEvent(new PointerEvent("pointerleave"));

    expect(stage.pointer.strong.value).toBeNull();
  });

  test("that rests notices when the line below it has moved away", () => {
    mouse.move(300, STOP, chart.element);

    chart.setTop(27_720);
    stage.pointer.refresh();

    expect(stage.pointer.strong.value).toBeNull();
  });
});

describe.each([
  ["while a drawing tool is in use", () => void (state.activeTool.value = "line")],
  ["on a phone whose panel is closed", () => void (state.layout.value = "phone")],
])("%s", (_, happens) => {
  test("nothing of the orders can be found or pulled", () => {
    happens();

    mouse.move(300, STOP, chart.element);
    mouse.down(chart.element, 300, STOP);
    mouse.move(300, STOP - 40, chart.element);

    expect(stage.presses()).toBe(1);
    expect(stage.pointer.strong.value).toBeNull();
    expect(stage.pointer.plusY.value).toBeNull();
    expect(stage.rowOf("stop-12")?.state).toBe("calm");
  });

  test("a finger on a chip scrolls the chart", () => {
    happens();

    createHand({ pointerType: "touch" }).down(stage.chipOf("stop-12"), 700, 350);

    expect(chart.isScaleHeld()).toBe(false);
  });
});

test("on a phone whose panel is open a finger pulls the chip as on every other screen", () => {
  state.layout.value = "phone";
  state.isPanelOpen.value = true;

  createHand({ pointerType: "touch" }).down(stage.chipOf("stop-12"), 700, 350);

  expect(chart.isScaleHeld()).toBe(true);
});

describe("the plus", () => {
  const AT = 200; // no line is near

  test("is at the height of the mouse", () => {
    mouse.move(300, AT, chart.element);
    expect(stage.pointer.plusY.value).toBe(AT);

    mouse.move(300, AT + 7, chart.element);
    expect(stage.pointer.plusY.value).toBe(AT + 7);
  });

  test.each([
    ["on a line", () => mouse.move(300, STOP, chart.element)],
    ["on a chip", () => mouse.move(700, 60, stage.chipOf("target-11"))],
    ["on the price axis", () => mouse.move(PANE.width + 10, AT, chart.element)],
    ["on the time axis", () => mouse.move(300, PANE.height + 10, chart.element)],
    ["on something else that lies on the chart", () => mouse.move(20, AT, stage.layer)],
    ["while the chart is being pulled", () => (mouse.down(chart.element, 300, AT), mouse.move(320, AT, chart.element))],
    ["when the mouse has left", () => void chart.root.dispatchEvent(new PointerEvent("pointerleave"))],
    ["for a finger", () => createHand({ pointerType: "touch" }).move(300, AT, chart.element)],
    ["for a pen", () => createHand({ pointerType: "pen" }).move(300, AT, chart.element)],
  ])("is away %s", (_, happens) => {
    mouse.move(300, AT, chart.element);

    happens();

    expect(stage.pointer.plusY.value).toBeNull();
  });

  test.each([
    ["the connection is lost", () => void (state.connection.value = "lost")],
    ["the desk is not ready", () => void (state.trade.value = tradeOf([], { link: "down" }))],
  ])("goes away when %s", (_, happens) => {
    mouse.move(300, AT, chart.element);

    happens();
    stage.pointer.refresh();

    expect(stage.pointer.plusY.value).toBeNull();
  });

  test("is there while some order can be sent: a blocked day bars new trades, not the way out", () => {
    const { day } = longTrade();
    const isBlocked = { day: { ...day, blocked: "Three losing trades today." } };
    mouse.move(300, AT, chart.element);

    state.trade.value = longTrade(isBlocked);
    stage.pointer.refresh();
    expect(stage.pointer.plusY.value).toBe(AT);

    state.trade.value = tradeOf([], isBlocked);
    stage.pointer.refresh();
    expect(stage.pointer.plusY.value).toBeNull();
  });

  test("says when a press would mean it", () => {
    mouse.move(PANE.width - 40, AT, chart.element);
    expect(chart.root.dataset["pull"]).toBeUndefined();

    mouse.move(PANE.width - 8, AT, chart.element);
    expect(chart.root.dataset["pull"]).toBe("new");

    state.connection.value = "lost";
    stage.pointer.refresh();
    expect(chart.root.dataset["pull"]).toBeUndefined();
  });

  test("a press on it chooses the price there and opens the ticket", () => {
    mouse.move(PANE.width - 8, AT, chart.element);

    mouse.down(chart.element, PANE.width - 8, AT);
    mouse.up(chart.element);

    expect(state.draftPrice.value).toBe(27650);
    expect(isPriceTicketOpen.value).toBe(true);
    expect(stage.presses()).toBe(0);
  });

  test("the new line can be pulled on without letting go", () => {
    mouse.move(PANE.width - 8, AT, chart.element);

    mouse.down(chart.element, PANE.width - 8, AT);
    mouse.move(PANE.width - 60, AT + 5 * TICK, chart.element);
    expect(state.draftPrice.value).toBe(27645);
    mouse.up(chart.element);

    expect(state.draftPrice.value).toBe(27645);
  });

  test("a press beside it belongs to the chart", () => {
    mouse.move(PANE.width - 40, AT, chart.element);
    mouse.down(chart.element, PANE.width - 40, AT);
    mouse.up(chart.element);
    mouse.move(PANE.width + 8, AT, chart.element);
    mouse.down(chart.element, PANE.width + 8, AT);
    mouse.up(chart.element);

    expect(stage.presses()).toBe(2);
    expect(state.draftPrice.value).toBeNull();
  });

  test("a finger at its place scrolls the chart", () => {
    createHand({ pointerType: "touch" }).down(chart.element, PANE.width - 8, AT);

    expect(stage.presses()).toBe(1);
    expect(state.draftPrice.value).toBeNull();
  });
});

describe("a fill below the mouse", () => {
  const found: PlacedMark = { mark: { bar: 3000, price: 27650, side: 1, isClosing: false, texts: ["x"] }, x: 300, y: 200 };

  test("is found, unless a line lies above it", () => {
    stage.putMark(found);

    mouse.move(300, 200, chart.element);
    expect(stage.pointer.mark.value).toBe(found);

    mouse.move(300, STOP, chart.element);
    expect(stage.pointer.mark.value).toBeNull();
  });

  test("is no longer meant when it has moved away", () => {
    stage.putMark(found);
    mouse.move(300, 200, chart.element);

    stage.putMark(null);
    stage.pointer.refresh();

    expect(stage.pointer.mark.value).toBeNull();
  });
});

test("after its end nothing listens any more", () => {
  mouse.down(chart.element, 300, STOP);

  stage.pointer.dispose();
  mouse.move(300, STOP - 40, chart.element);
  mouse.up(chart.element);
  mouse.down(chart.element, 300, STOP);

  expect(stage.presses()).toBe(1);
  expect(chart.isScaleHeld()).toBe(false);
  expect(chart.root.dataset["pull"]).toBeUndefined();
});
