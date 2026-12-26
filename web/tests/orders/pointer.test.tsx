// @vitest-environment happy-dom
import { render } from "preact";
import { afterEach, beforeEach, describe, expect, test } from "vitest";
import { listenToKeys } from "../../src/keys.ts";
import { Chips } from "../../src/orders/chips.tsx";
import type { PlacedMark } from "../../src/orders/fill_painter.ts";
import { createPointer, type Pointer } from "../../src/orders/pointer.ts";
import { createScene, type Scene } from "../../src/orders/scene.ts";
import { isPriceTicketOpen } from "../../src/settings.ts";
import * as state from "../../src/state.ts";
import { type FakeServer, openPage } from "../fake_page.ts";
import { group, leg, longTrade, tradeOf } from "./build.ts";
import { createFakeChart, type FakeChart, PANE } from "./fake_chart.ts";
import { createHand, type Hand } from "./hand.ts";

// The long trade on the fake chart: its target lies at y = 116, its average at 268, its stop here.
const STOP = 344;
const TICK = 4;

let page: FakeServer;
let chart: FakeChart;
let scene: Scene;
let pointer: Pointer;
let mouse: Hand;
let layer: HTMLElement;
let mark: PlacedMark | null;
let stopKeys: () => void;
/** The presses that reached the library below. */
let presses: number;

beforeEach(() => {
  page = openPage();
  state.status.value = null;
  state.draftPrice.value = state.draftPair.value = state.activeTool.value = null;
  isPriceTicketOpen.value = false;
  state.trade.value = longTrade();
  [chart, scene, mark, presses] = [createFakeChart(), createScene(), null, 0];
  layer = document.createElement("div");
  chart.root.append(layer);
  render(<Chips rows={scene.rows} />, layer);
  pointer = createPointer({ chart, rows: scene.rows, fillAt: () => mark });
  chart.element.addEventListener("pointerdown", () => void (presses += 1), { capture: true });
  stopKeys = listenToKeys(window);
  mouse = createHand();
});
afterEach(() => {
  pointer.dispose();
  scene.dispose();
  stopKeys();
  render(null, layer);
  document.body.replaceChildren();
});

const priceOf = (key: string): number | undefined => scene.rows.value.find((row) => row.key === key)?.price;
const stateOf = (key: string): string | undefined => scene.rows.value.find((row) => row.key === key)?.state;
const chipOf = (key: string): HTMLElement => {
  const chip = layer.querySelector<HTMLElement>(`[data-row="${key}"]`);
  if (chip === null) throw new Error(`no chip ${key}`);
  return chip;
};
const answered = (): Promise<void> => new Promise((resolve) => setTimeout(resolve));
const moves = (): readonly unknown[] => page.commands.map((command) => (command.c === "move" ? command.price : command.c));
const pressKey = (key: string): KeyboardEvent => {
  const event = new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true });
  document.body.dispatchEvent(event);
  return event;
};

describe("a mouse over the chart", () => {
  test.each([STOP - 5, STOP, STOP + 5])("finds the line that is not farther away than five pixels: %s", (y) => {
    mouse.move(300, y, chart.element);

    expect(pointer.strong.value).toBe("stop-12");
    expect(chart.root.dataset["pull"]).toBe("possible");
  });

  test("finds nothing beside the lines", () => {
    mouse.move(300, STOP - 6, chart.element);

    expect(pointer.strong.value).toBeNull();
    expect(chart.root.dataset["pull"]).toBeUndefined();
  });

  test("does not find the position, which nobody can pull", () => {
    mouse.move(300, 268, chart.element);

    expect(pointer.strong.value).toBeNull();
  });

  test("finds the line of a chip, wherever the chip lies", () => {
    mouse.move(700, 60, chipOf("target-11"));

    expect(pointer.strong.value).toBe("target-11");
  });

  test("a line that cannot be pulled now is shown from its chip, but offers nothing", () => {
    state.trade.value = tradeOf([group("o", [leg(12, "stop", 27614, { status: "cancelling" })])]);
    render(<Chips rows={scene.rows} />, layer);

    mouse.move(700, 350, chipOf("stop-12"));

    expect(pointer.strong.value).toBe("stop-12");
    expect(chart.root.dataset["pull"]).toBeUndefined();
  });

  test("forgets the line when it leaves", () => {
    mouse.move(300, STOP, chart.element);

    chart.root.dispatchEvent(new PointerEvent("pointerleave"));

    expect(pointer.strong.value).toBeNull();
  });

  test("that rests notices when the line below it has moved away", () => {
    mouse.move(300, STOP, chart.element);

    chart.setTop(27_720);
    pointer.refresh();

    expect(pointer.strong.value).toBeNull();
  });
});

describe("pulling a line with the mouse", () => {
  test("it keeps its distance from the pointer and goes from tick to tick", async () => {
    mouse.down(chart.element, 300, STOP + 3);
    mouse.move(300, STOP + 3 - 5 * TICK, chart.element);
    expect(priceOf("stop-12")).toBe(27619);
    mouse.move(300, STOP + 3 - 6 * TICK - 1, chart.element);
    expect(priceOf("stop-12")).toBe(27620);
    mouse.up(chart.element);
    await answered();

    expect(moves()).toEqual([27620]);
    expect(presses).toBe(0);
  });

  test("the line of the hand stays the strong one, whatever it passes", () => {
    mouse.down(chart.element, 300, STOP);
    mouse.move(300, 240, chart.element);

    expect(pointer.strong.value).toBe("stop-12");
    expect(chart.root.dataset["pull"]).toBe("active");
  });

  test("of two lines the nearer one is taken", () => {
    state.trade.value = tradeOf([group("o", [leg(12, "stop", 27614), leg(13, "stop", 27616, { side: 1 })])]);

    mouse.down(chart.element, 300, STOP - 5);
    mouse.move(300, STOP - 5 + 2 * TICK, chart.element);

    expect(stateOf("stop-13")).not.toBe("calm");
    expect(stateOf("stop-12")).toBe("calm");
  });

  test("of lines at one price the one on top is taken", () => {
    state.draftPrice.value = 27614;

    mouse.down(chart.element, 300, STOP);
    mouse.move(300, STOP - 2 * TICK, chart.element);

    expect(state.draftPrice.value).toBe(27616);
    expect(stateOf("stop-12")).toBe("calm");
  });

  test("a line on its way to another price is pulled from where it was grabbed", () => {
    state.trade.value = longTrade({ groups: [group("o", [leg(12, "stop", 27614, { asked: 27624 })])] });

    mouse.down(chart.element, 300, STOP - 10 * TICK);
    mouse.move(300, STOP - 9 * TICK, chart.element);

    expect(priceOf("stop-12")).toBe(27623);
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

  test("a line between two ticks at the edge stays visible as well", () => {
    chart.setTop(27_700.4);
    mouse.down(chart.element, 300, STOP + 2);

    mouse.move(300, -300, chart.element);
    expect(priceOf("stop-12")).toBe(27700);
    mouse.move(300, 900, chart.element);
    expect(priceOf("stop-12")).toBe(27601);
  });

  test("nothing happens on an empty chart", () => {
    chart.setBars([]);

    mouse.down(chart.element, 300, STOP);
    mouse.move(300, 300, chart.element);

    expect(presses).toBe(1);
    expect(stateOf("stop-12")).toBe("calm");
  });
});

describe("pulling a chip", () => {
  test("moves its line by as much as the pointer, wherever the chip lies", async () => {
    mouse.down(chipOf("target-11"), 700, 60);
    mouse.move(700, 60 + 4 * TICK, chipOf("target-11"));
    mouse.up(chipOf("target-11"));
    await answered();

    expect(moves()).toEqual([27667]);
  });

  test("a line below the visible prices is brought back from its chip at the edge", () => {
    chart.setTop(27_750); // the stop is 144 px below the pane now
    mouse.down(chipOf("stop-12"), 700, 390);

    mouse.move(700, 390 - 10 * TICK, chipOf("stop-12"));
    expect(priceOf("stop-12")).toBe(27624);

    mouse.move(700, 900, chipOf("stop-12"));
    expect(priceOf("stop-12")).toBe(27614);
  });

  test("a press on its key is not a drag", async () => {
    const key = chipOf("target-11").querySelector("button");
    if (key === null) throw new Error("no key");

    mouse.down(key, 720, 110);
    mouse.move(720, 150, key);
    mouse.up(key);
    await answered();

    expect(moves()).toEqual(["cancel"]);
    expect(priceOf("target-11")).toBe(27671);
  });

  test("works with a finger, while the line does not: that is where the chart is scrolled", async () => {
    const finger = createHand({ pointerType: "touch" });

    finger.down(chart.element, 300, STOP);
    finger.move(300, STOP - 40, chart.element);
    finger.up(chart.element);
    expect(stateOf("stop-12")).toBe("calm");
    expect(presses).toBe(1);

    finger.down(chipOf("stop-12"), 700, 356);
    finger.move(700, 356 - 10 * TICK, chipOf("stop-12"));
    finger.up(chipOf("stop-12"));
    await answered();
    expect(moves()).toEqual([27624]);
  });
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
    await answered();

    expect(stateOf("stop-12")).toBe("calm");
    expect(page.commands).toEqual([]);
    expect(pressKey("Escape").defaultPrevented).toBe(false);
  });

  test("not with another key", () => {
    pressKey("Enter");

    expect(stateOf("stop-12")).toBe("hand");
  });

  test.each([
    ["the order is filled", () => void (state.trade.value = tradeOf([]))],
    ["the order is cancelled", () => void (state.trade.value = tradeOf([group("o", [leg(12, "stop", 27614, { status: "cancelling" })])]))],
    ["the connection is lost", () => void (state.connection.value = "lost")],
    ["a drawing tool is chosen", () => void (state.activeTool.value = "line")],
    ["the chart shows another contract", () => void (state.market.value = null)],
  ])("when %s", async (_, happens) => {
    happens();
    expect(chart.isScaleHeld()).toBe(false);
    expect(pointer.strong.value).toBeNull();
    mouse.move(300, STOP - 8 * TICK, chart.element);
    mouse.up(chart.element);
    await answered();

    expect(page.commands).toEqual([]);
    expect(stateOf("stop-12")).not.toBe("hand");
  });
});

describe("while a drawing tool is in use", () => {
  test("nothing of the orders can be found or pulled", () => {
    state.activeTool.value = "line";

    mouse.move(300, STOP, chart.element);
    mouse.down(chart.element, 300, STOP);
    mouse.move(300, STOP - 40, chart.element);

    expect(presses).toBe(1);
    expect(pointer.strong.value).toBeNull();
    expect(pointer.plusY.value).toBeNull();
    expect(stateOf("stop-12")).toBe("calm");
  });
});

describe("the plus", () => {
  const AT = 200; // no line is near

  test("is at the height of the mouse", () => {
    mouse.move(300, AT, chart.element);
    expect(pointer.plusY.value).toBe(AT);

    mouse.move(300, AT + 7, chart.element);
    expect(pointer.plusY.value).toBe(AT + 7);
  });

  test.each([
    ["on a line", () => mouse.move(300, STOP, chart.element)],
    ["on a chip", () => mouse.move(700, 60, chipOf("target-11"))],
    ["on the price axis", () => mouse.move(PANE.width + 10, AT, chart.element)],
    ["on the time axis", () => mouse.move(300, PANE.height + 10, chart.element)],
    ["on something else that lies on the chart", () => mouse.move(20, AT, layer)],
    ["while the chart is being pulled", () => (mouse.down(chart.element, 300, AT), mouse.move(320, AT, chart.element))],
    ["when the mouse has left", () => void chart.root.dispatchEvent(new PointerEvent("pointerleave"))],
    ["for a finger", () => createHand({ pointerType: "touch" }).move(300, AT, chart.element)],
    ["for a pen", () => createHand({ pointerType: "pen" }).move(300, AT, chart.element)],
  ])("is away %s", (_, happens) => {
    mouse.move(300, AT, chart.element);

    happens();

    expect(pointer.plusY.value).toBeNull();
  });

  test.each([
    ["the connection is lost", () => void (state.connection.value = "lost")],
    ["the desk is not ready", () => void (state.trade.value = tradeOf([], { link: "down" }))],
  ])("goes away when %s", (_, happens) => {
    mouse.move(300, AT, chart.element);

    happens();
    pointer.refresh();

    expect(pointer.plusY.value).toBeNull();
  });

  test("says when a press would mean it", () => {
    mouse.move(PANE.width - 40, AT, chart.element);
    expect(chart.root.dataset["pull"]).toBeUndefined();

    mouse.move(PANE.width - 8, AT, chart.element);
    expect(chart.root.dataset["pull"]).toBe("new");

    state.connection.value = "lost";
    pointer.refresh();
    expect(chart.root.dataset["pull"]).toBeUndefined();
  });

  test("a press on it chooses the price there and opens the ticket", () => {
    mouse.move(PANE.width - 8, AT, chart.element);

    mouse.down(chart.element, PANE.width - 8, AT);
    mouse.up(chart.element);

    expect(state.draftPrice.value).toBe(27650);
    expect(isPriceTicketOpen.value).toBe(true);
    expect(presses).toBe(0);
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

    expect(presses).toBe(2);
    expect(state.draftPrice.value).toBeNull();
  });

  test("a finger at its place scrolls the chart", () => {
    createHand({ pointerType: "touch" }).down(chart.element, PANE.width - 8, AT);

    expect(presses).toBe(1);
    expect(state.draftPrice.value).toBeNull();
  });
});

describe("a fill below the mouse", () => {
  const found: PlacedMark = { mark: { bar: 3000, price: 27650, side: 1, isClosing: false, texts: ["x"] }, x: 300, y: 200 };

  test("is found, unless a line lies above it", () => {
    mark = found;

    mouse.move(300, 200, chart.element);
    expect(pointer.mark.value).toBe(found);

    mouse.move(300, STOP, chart.element);
    expect(pointer.mark.value).toBeNull();
  });

  test("is no longer meant when it has moved away", () => {
    mark = found;
    mouse.move(300, 200, chart.element);

    mark = null;
    pointer.refresh();

    expect(pointer.mark.value).toBeNull();
  });
});

test("after its end nothing listens any more", () => {
  mouse.down(chart.element, 300, STOP);

  pointer.dispose();
  mouse.move(300, STOP - 40, chart.element);
  mouse.up(chart.element);
  mouse.down(chart.element, 300, STOP);

  expect(presses).toBe(1);
  expect(chart.isScaleHeld()).toBe(false);
  expect(chart.root.dataset["pull"]).toBeUndefined();
});
