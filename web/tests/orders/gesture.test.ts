// @vitest-environment happy-dom
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { type Gesture, listenToHolds } from "../../src/orders/gesture.ts";
import { createHand } from "./hand.ts";

/** What the thing in the hand was told. */
let told: string[];
/** The events that reached the chart below. */
let passed: string[];
let gesture: Gesture;
let chart: HTMLElement;
let isLoose: boolean;

const EVENTS = ["pointerdown", "pointermove", "mousedown", "mousemove", "touchstart", "wheel", "click", "dblclick"];

beforeEach(() => {
  [told, passed, isLoose] = [[], [], false];
  const container = document.createElement("div");
  chart = document.createElement("div");
  container.append(chart);
  document.body.append(container);
  // The drawing library listens in the capture phase too, one element further down.
  for (const type of EVENTS) chart.addEventListener(type, () => passed.push(type), { capture: true });
  gesture = listenToHolds({
    container,
    grab: () =>
      isLoose
        ? null
        : {
            move: (dy) => told.push(`move ${dy}`),
            drop: () => told.push("drop"),
            cancel: () => told.push("cancel"),
          },
  });
});
afterEach(() => {
  gesture.dispose();
  document.body.replaceChildren();
  vi.restoreAllMocks();
});

describe("a press that takes hold of something", () => {
  test("pulls it along and drops it where it was moved last", () => {
    const hand = createHand();

    hand.down(chart, 100, 200);
    hand.move(100, 210, chart);
    hand.move(130, 190, chart);
    hand.up(chart);

    expect(told).toEqual(["move 10", "move -10", "drop"]);
  });

  test("is seen neither by the chart nor by the drawings", () => {
    const hand = createHand();

    hand.down(chart, 100, 200);
    hand.move(100, 210, chart);
    hand.up(chart);
    chart.dispatchEvent(new MouseEvent("dblclick", { bubbles: true, detail: 2 }));

    expect(passed).toEqual([]);
  });

  test("goes on outside of the chart", () => {
    const hand = createHand();

    hand.down(chart, 100, 200);
    hand.move(100, 215, chart);
    hand.move(900, 230, document.body);
    hand.up(document.body);

    expect(told).toEqual(["move 15", "move 30", "drop"]);
  });

  test("keeps the pointer, so that no key it passes on its way shows what it would do", () => {
    const capture = vi.spyOn(HTMLElement.prototype, "setPointerCapture");

    createHand({ pointerId: 7 }).down(chart, 100, 200);

    expect(capture.mock.contexts).toEqual([chart.parentElement]);
    expect(capture).toHaveBeenCalledWith(7);
  });

  test("the wheel neither zooms nor scrolls meanwhile", () => {
    const hand = createHand();
    const turn = (): boolean => chart.dispatchEvent(new WheelEvent("wheel", { bubbles: true, cancelable: true, deltaY: 40 }));

    hand.down(chart, 100, 200);
    const isPageScrolled = turn();
    hand.up(chart);
    turn();

    expect(isPageScrolled).toBe(false);
    expect(passed).toEqual(["wheel"]);
  });

  test("a click does not move anything, although no hand is perfectly still", () => {
    const hand = createHand();

    hand.down(chart, 100, 200);
    hand.move(104, 202, chart);
    hand.up(chart);

    expect(told).toEqual(["cancel"]);
  });

  test("a finger may tremble more than a mouse", () => {
    const finger = createHand({ pointerType: "touch" });

    finger.down(chart, 100, 200);
    finger.move(100, 206, chart);
    finger.move(100, 212, chart);
    finger.move(100, 201, chart);
    finger.up(chart);

    expect(told).toEqual(["move 12", "move 1", "drop"]);
    expect(passed).toEqual([]);
  });

  test.each([
    ["mouse", 250, 20],
    ["touch", 60, 40],
  ] as const)("a way to the side pulls nothing, although no hand keeps quite level: %s", (pointerType, dx, dy) => {
    const hand = createHand({ pointerType });

    hand.down(chart, 300, 200);
    hand.move(300 - dx / 2, 200 + dy / 2, chart);
    hand.move(300 - dx, 200 + dy, chart);
    hand.up(chart);

    expect(told).toEqual(["cancel"]);
  });

  test("a mouse may go to its price on a slant, and to the side once it pulls", () => {
    const hand = createHand();

    hand.down(chart, 300, 200);
    hand.move(280, 210, chart);
    hand.move(100, 215, chart);
    hand.up(chart);

    expect(told).toEqual(["move 10", "move 15", "drop"]);
  });
});

describe("a press that takes hold of nothing", () => {
  test("belongs to the chart", () => {
    isLoose = true;
    const hand = createHand();

    hand.down(chart, 100, 200);
    hand.move(100, 210, chart);
    hand.up(chart);

    expect(told).toEqual([]);
    expect(passed).toEqual(["pointerdown", "mousedown", "pointermove", "mousemove", "click"]);
  });

  test.each([
    ["with the right button", { button: 2 }],
    ["with the control key, the second button of a Mac", { ctrlKey: true }],
    ["with a second finger", { pointerType: "touch", isPrimary: false }],
  ] as const)("%s", (_, options) => {
    createHand(options).down(chart, 100, 200);

    expect(told).toEqual([]);
    expect(passed).toContain("pointerdown");
  });

  test("the first click after a drag is the chart's again", () => {
    const hand = createHand();
    hand.down(chart, 100, 200);
    hand.up(chart);
    isLoose = true;

    hand.down(chart, 300, 200);
    hand.up(chart);

    expect(passed).toEqual(["pointerdown", "mousedown", "click"]);
  });
});

test("a key that is pressed with the keyboard after a drag still works", () => {
  const hand = createHand();
  hand.down(chart, 100, 200);
  hand.up(chart);
  passed = [];

  chart.dispatchEvent(new MouseEvent("click", { bubbles: true, detail: 0 }));

  expect(passed).toEqual(["click"]);
});

describe("a drag ends without a result", () => {
  test.each([
    ["the browser takes the pointer away", (hand: ReturnType<typeof createHand>) => hand.lose()],
    ["the window loses the focus", () => void window.dispatchEvent(new Event("blur"))],
    ["somebody ends it", () => void gesture.cancel()],
    ["the layer goes away", () => gesture.dispose()],
  ])("when %s", (_, happens) => {
    const hand = createHand();
    hand.down(chart, 100, 200);
    hand.move(100, 220, chart);

    happens(hand);
    hand.move(100, 240, chart);
    hand.up(chart);

    expect(told).toEqual(["move 20", "cancel"]);
  });

  test("but not when the press only takes the focus out of a field", () => {
    const field = document.createElement("input");
    document.body.append(field);
    const hand = createHand();

    hand.down(chart, 100, 200);
    field.dispatchEvent(new FocusEvent("blur"));
    hand.move(100, 220, chart);
    hand.up(chart);

    expect(told).toEqual(["move 20", "drop"]);
  });

  test.each([
    ["without the page hearing of it", 0],
    ["while the right one is pressed, for which no release is reported", 2],
  ])("when the button was let go %s", (_, buttons) => {
    createHand().down(chart, 100, 200);

    chart.dispatchEvent(new PointerEvent("pointermove", { bubbles: true, pointerId: 1, pointerType: "mouse", clientX: 100, clientY: 230, buttons }));

    expect(told).toEqual(["cancel"]);
  });

  test("and says whether there was one", () => {
    const before = gesture.cancel();
    createHand().down(chart, 100, 200);

    expect([before, gesture.cancel(), gesture.cancel()]).toEqual([false, true, false]);
  });
});

describe("a second finger during a drag", () => {
  test("changes nothing and never reaches the chart", () => {
    const first = createHand({ pointerType: "touch" });
    const second = createHand({ pointerType: "touch", pointerId: 2, isPrimary: false });
    first.down(chart, 100, 200);
    first.move(100, 220, chart);

    second.down(chart, 300, 100);
    second.move(300, 50, chart);
    second.up(chart);
    first.move(100, 230, chart);
    first.up(chart);

    expect(told).toEqual(["move 20", "move 30", "drop"]);
    expect(passed).toEqual([]);
  });

  test("a menu that would swallow the release does not open", () => {
    createHand().down(chart, 100, 200);
    const during = new MouseEvent("contextmenu", { bubbles: true, cancelable: true });
    chart.dispatchEvent(during);
    gesture.cancel();
    const after = new MouseEvent("contextmenu", { bubbles: true, cancelable: true });
    chart.dispatchEvent(after);

    expect([during.defaultPrevented, after.defaultPrevented]).toEqual([true, false]);
  });
});
