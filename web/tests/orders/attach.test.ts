// @vitest-environment happy-dom
import { options } from "preact";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { listenToKeys } from "../../src/keys.ts";
import { attachOrders } from "../../src/orders/attach.ts";
import type { Trade } from "../../src/protocol.ts";
import { isPriceTicketOpen } from "../../src/settings.ts";
import * as state from "../../src/state.ts";
import { theme } from "../../src/theme.ts";
import { answerQuestion, CONTRACT, type FakeServer, MES, openPage, positionOf } from "../fake_page.ts";
import { fill, group, leg, longTrade, tradeOf, waitingGroup } from "./build.ts";
import { AXIS, createFakeChart, type FakeChart, type Painted, PANE } from "./fake_chart.ts";
import { createHand } from "./hand.ts";

const STOP = 344; // the height of the stop of the long trade
const CHIP = 22;

let page: FakeServer;
let chart: FakeChart;
let detach: () => void;
let stopKeys: () => void;

beforeEach(() => {
  page = openPage();
  // The elements follow at once, not a moment later.
  options.debounceRendering = (run) => run();
  state.status.value = null;
  state.preview.value = state.draftPrice.value = state.draftPair.value = state.activeTool.value = null;
  isPriceTicketOpen.value = false;
  chart = createFakeChart();
  detach = attachOrders(chart, { isPhone: false });
  stopKeys = listenToKeys(window);
});
afterEach(() => {
  detach();
  stopKeys();
  document.body.replaceChildren();
  vi.restoreAllMocks();
});

function show(trade: Trade): Painted {
  state.trade.value = trade;
  return chart.paint();
}

/** Attaches the orders anew, on a screen that is touched. */
function touchScreen({ isPhone = false } = {}): EventTarget {
  detach();
  const touch = Object.assign(new EventTarget(), { matches: true });
  vi.spyOn(window, "matchMedia").mockReturnValue(touch as MediaQueryList);
  detach = attachOrders(chart, { isPhone });
  return touch;
}

const layer = (): HTMLElement => {
  const element = chart.root.querySelector<HTMLElement>(".order-layer");
  if (element === null) throw new Error("no layer");
  return element;
};
const chips = (): readonly HTMLElement[] => [...layer().querySelectorAll<HTMLElement>(".order-chip")].filter((chip) => !chip.hidden);
const chipOf = (key: string): HTMLElement => {
  const chip = chips().find(({ dataset }) => dataset["row"] === key);
  if (chip === undefined) throw new Error(`no visible chip ${key}`);
  return chip;
};
/** The middle of a chip. */
const heightOf = (key: string): number => Number.parseFloat(chipOf(key).style.getPropertyValue("--y")) + CHIP / 2;
/** From top to bottom. */
const linesAt = ({ drawn }: Painted): readonly number[] => {
  const lines = drawn.filter(({ kind, points }) => kind === "line" && points[1]?.[0] === PANE.width);
  return lines.map(({ points }) => Math.round(points[0]?.[1] ?? 0)).toSorted((a, b) => a - b);
};
const answered = (): Promise<void> => new Promise((resolve) => setTimeout(resolve));

describe("the orders on the chart", () => {
  test("have a line, a price on the axis and a chip beside the line", () => {
    const painted = show(longTrade());

    expect(linesAt(painted)).toEqual([116, 268, 344]);
    expect(painted.labels.map(({ text }) => text)).toEqual(["6917.75", "6903.50"]);
    expect(chips().map(({ textContent }) => textContent)).toEqual([
      "Long 26908.25+$17.50",
      "Target 26917.75+$95.00\u00d7",
      "Stop 26903.50\u2212$47.50\u00d7",
    ]);
    expect([heightOf("target-11"), heightOf("stop-12")]).toEqual([116 - 12, STOP + 12]);
  });

  test("stay on their prices in the same frame in which the chart moves", () => {
    show(longTrade());

    chart.setTop(27_710);
    const painted = chart.paint();

    expect(linesAt(painted)).toEqual([156, 308, 384]);
    expect([heightOf("target-11"), heightOf("stop-12")]).toEqual([156 - 12, 400 - 11]);
  });

  test("ask for a repaint when they change, and only then", () => {
    show(longTrade());
    const before = chart.wakes();

    state.lastPrice.value = 27641;
    state.bid.value = 27641;
    state.ask.value = 27642;
    expect(chart.wakes()).toBe(before);

    state.trade.value = tradeOf([]);
    expect(chart.wakes()).toBe(before + 1);
  });

  test("the running result follows the price without a repaint", () => {
    show(longTrade());

    state.lastPrice.value = 27641;

    expect(chipOf("position").textContent).toContain("+$20.00");
  });

  test("moving one line leaves the elements of the others alone", async () => {
    show(longTrade());
    const changes: MutationRecord[] = [];
    const observer = new MutationObserver((records) => void changes.push(...records));
    observer.observe(chipOf("target-11"), { subtree: true, attributes: true, childList: true, characterData: true });
    const mouse = createHand();

    mouse.down(chart.element, 300, STOP);
    mouse.move(300, STOP - 12, chart.element);
    chart.paint();
    await answered();

    expect(heightOf("stop-12")).toBe(STOP);
    expect(changes).toEqual([]);
    observer.disconnect();
  });

  test("chips keep clear of the axis, however wide it is", () => {
    show(longTrade());

    expect(layer().style.getPropertyValue("--axis")).toBe(`${AXIS}px`);
  });

  test("a line outside of the visible prices leaves its chip at the edge", () => {
    show(longTrade());

    chart.setTop(27_730);
    chart.paint();

    expect(chipOf("stop-12").dataset["edge"]).toBe("down");
    expect(heightOf("stop-12")).toBe(400 - 11);
  });

  test("another contract and another tick size", () => {
    show(longTrade());
    const coin = { ...MES, symbol: "MBT", tickSize: 5, decimals: 0, tickValue: 0.5 };

    state.market.value = { symbol: "MBT", instrument: coin, contract: { ...CONTRACT, id: 77 }, roll: null };
    expect(chart.paint().labels).toEqual([]);
    expect(chips()).toEqual([]);

    const waiting = { ...waitingGroup(), symbol: "MBT", contractId: 77 };
    expect(show(tradeOf([waiting])).labels.map(({ text }) => text).toSorted()).toEqual(["138155", "138240", "138410"]);
    expect(chipOf("entry-1").textContent).toContain("risk $8.50");
  });

  test("an empty chart shows nothing and gets everything with its first bars", () => {
    const { bars } = chart.bars;
    chart.setBars([]);

    expect(show(longTrade())).toEqual({ drawn: [], labels: [] });
    expect(chips()).toEqual([]);

    chart.setBars(bars);
    expect(linesAt(chart.paint())).toHaveLength(3);
    expect(chips()).toHaveLength(3);
  });

  test("lines and chips stay without a connection, but pale", () => {
    show(longTrade());

    state.connection.value = "lost";
    const painted = chart.paint();

    expect(linesAt(painted)).toHaveLength(3);
    expect(painted.drawn.filter(({ kind }) => kind === "line").every(({ alpha }) => alpha < 0.6)).toBe(true);
    expect(layer().dataset["pale"]).toBe("true");
    state.connection.value = "live";
    chart.paint();
    expect(layer().dataset["pale"]).toBe("false");
  });
});

describe("pulling a line", () => {
  test("moves line, label and chip together, and sends the price that is shown", async () => {
    show(longTrade());
    const mouse = createHand();

    mouse.down(chart.element, 300, STOP);
    mouse.move(300, STOP - 24, chart.element);
    const painted = chart.paint();
    expect(painted.labels.map(({ text }) => text)).toContain("6905.00");
    expect(chipOf("stop-12").textContent).toBe("Stop 26905.00\u2212$32.50\u00d7");
    expect(heightOf("stop-12")).toBe(STOP - 24 + 12);
    mouse.up(chart.element);
    await answered();

    expect(page.commands).toEqual([{ c: "move", orderIds: [12], price: 27620 }]);
  });

  test("down through the last price pushes the other chips away, not its own", () => {
    show(tradeOf([group("o", [leg(12, "stop", 27631), leg(13, "stop", 27627)])]));
    const mouse = createHand();
    const distance = heightOf("stop-12") - 276;

    mouse.down(chart.element, 300, 276);
    mouse.move(300, 276 + 12, chart.element);
    chart.paint();

    expect(heightOf("stop-12") - 288).toBe(distance);
    expect(Math.abs(heightOf("stop-13") - heightOf("stop-12"))).toBeGreaterThanOrEqual(CHIP);
  });

  test("a looser stop is asked about, and no puts it back", async () => {
    show(longTrade());
    const mouse = createHand();

    mouse.down(chart.element, 300, STOP);
    mouse.move(300, STOP + 20, chart.element);
    mouse.up(chart.element);
    answerQuestion(false);
    await answered();
    chart.paint();

    expect(page.commands).toEqual([]);
    expect(heightOf("stop-12")).toBe(STOP + 12);
  });
});

describe("a chip that slides into the place of another one", () => {
  const crossOf = (key: string): HTMLButtonElement => {
    const cross = chipOf(key).querySelector<HTMLButtonElement>("[data-look=close]");
    if (cross === null) throw new Error(`no cross on ${key}`);
    return cross;
  };
  /** Presses the cross of the draft, and `pause` later the one that has come there. */
  const pressTwice = (pointerType: "mouse" | "touch", pause: number): void => {
    const hand = createHand({ pointerType });
    const y = heightOf("draft");
    hand.down(crossOf("draft"), 700, y);
    hand.up();
    chart.paint();
    vi.advanceTimersByTime(pause);
    expect(heightOf("target-11")).toBe(y);
    hand.down(crossOf("target-11"), 700, y);
    hand.up();
  };

  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["performance"] });
    // Both lines are at the upper edge: their chips lie one below the other.
    chart.setTop(27_675);
    show(longTrade());
    state.draftPrice.value = 27_672;
    chart.paint();
    vi.advanceTimersByTime(1000);
  });
  afterEach(() => void vi.useRealTimers());

  test.each(["mouse", "touch"] as const)("does not get the second press of a double click with the %s", async (pointerType) => {
    pressTwice(pointerType, 200);
    await answered();

    expect(state.draftPrice.value).toBeNull();
    expect(page.commands).toEqual([]);
  });

  test("can be pressed when it has been there for a while", async () => {
    pressTwice("mouse", 400);
    await answered();

    expect(page.commands).toMatchObject([{ c: "cancel", orderIds: [11] }]);
  });

  test("is not pulled by a press that was meant for the other one", () => {
    const mouse = createHand();
    const y = heightOf("draft");
    state.draftPrice.value = null;
    chart.paint();

    mouse.down(chipOf("target-11"), 600, y);
    mouse.move(600, y + 12, chart.element);
    chart.paint();

    expect(chipOf("target-11").dataset["state"]).toBe("calm");
    mouse.up(chart.element);
  });
});

describe("the plus", () => {
  const plus = (): HTMLButtonElement | null => layer().querySelector("button.order-plus");

  test("follows the mouse and opens the ticket", () => {
    show(longTrade());
    const mouse = createHand();
    expect(plus()).toBeNull();

    mouse.move(PANE.width - 5, 200, chart.element);
    expect(plus()?.style.getPropertyValue("--y")).toBe("200px");
    mouse.down(chart.element, PANE.width - 5, 200);
    mouse.up(chart.element);
    chart.paint();

    expect(state.draftPrice.value).toBe(27650);
    expect(isPriceTicketOpen.value).toBe(true);
    expect(chipOf("draft").textContent).toBe("6912.50Buy stop 1Set target\u00d7");
  });

  test("is a key with a name that does the same when something else than a mouse presses it", () => {
    show(longTrade());
    createHand().move(300, 200, chart.element);

    expect(plus()?.getAttribute("aria-label")).toBe("Choose 6912.50 for an order");
    plus()?.click();

    expect(state.draftPrice.value).toBe(27650);
    expect(isPriceTicketOpen.value).toBe(true);
  });
});

describe("fills", () => {
  test("are marked on their bar and tell what they were when the mouse is on them", () => {
    const painted = show(tradeOf([], { fills: [fill("a", 1, 27633, { time: 5700 })] }));
    const [mark] = painted.drawn.filter(({ kind }) => kind === "shape");
    const [x, y] = mark?.points[0] ?? [0, 0];
    expect(mark?.colour).toBe(theme.target);

    createHand().move(x, y + 5, chart.element);

    const hint = layer().querySelector<HTMLElement>("[role=tooltip]");
    expect(hint?.textContent).toMatch(/^\d\d:\d\d Bought 1 at 6908\.25$/);
    expect(hint?.style.getPropertyValue("--x")).toBe(`${x}px`);
    expect(hint?.dataset["side"]).toBe("buy");

    createHand().move(300, 60, chart.element);
    expect(layer().querySelector("[role=tooltip]")).toBeNull();
  });
});

describe("the layer above the chart", () => {
  test("hands the wheel on to the chart, so that a chip does not stop the zoom", () => {
    show(longTrade());
    const wheels: number[] = [];
    chart.element.addEventListener("wheel", (event) => {
      wheels.push(event.deltaY);
      event.preventDefault();
    });
    const turn = new WheelEvent("wheel", { bubbles: true, cancelable: true, deltaY: 40 });

    chipOf("stop-12").dispatchEvent(turn);

    expect(wheels).toEqual([40]);
    expect(turn.defaultPrevented).toBe(true);
  });

  test("lets the pointer through while a drawing tool is in use", () => {
    show(longTrade());

    state.activeTool.value = "line";

    expect(layer().dataset["through"]).toBe("true");
  });

  test("only shows the orders on a phone whose panel is closed: small chips without keys, and the pointer goes through", () => {
    touchScreen({ isPhone: true });
    state.layout.value = "phone";

    show(longTrade());
    expect(layer().dataset).toMatchObject({ through: "true", keys: "false" });
    expect(layer().style.getPropertyValue("--chip")).toBe("22px");

    const wakes = chart.wakes();
    state.isPanelOpen.value = true;
    expect(chart.wakes()).toBe(wakes + 1);
    chart.paint();
    expect(layer().dataset).toMatchObject({ through: "false", keys: "true" });
    expect(layer().style.getPropertyValue("--chip")).toBe("32px");
  });

  test("has its chips beside the newest bar, and on a phone, where there is no room for them, at the other edge", () => {
    /** The position lies so near to the last price that its chip has to make room. */
    const leader = (): readonly number[] => {
      const lines = show(longTrade()).drawn.filter(({ kind, points }) => kind === "line" && points[1]?.[0] !== PANE.width);
      return lines.flatMap(({ points }) => points.map(([x]) => x));
    };
    expect(layer().dataset["chips"]).toBe("right");
    expect(Math.min(...leader())).toBeGreaterThan(PANE.width / 2);

    touchScreen({ isPhone: true });

    expect(layer().dataset["chips"]).toBe("left");
    expect(Math.max(...leader())).toBeLessThan(PANE.width / 2);
  });

  test("has larger chips for fingers, until a mouse is there", () => {
    const touch = touchScreen();

    show(longTrade());
    expect(layer().style.getPropertyValue("--chip")).toBe("32px");
    expect(chipOf("stop-12").style.getPropertyValue("--y")).toBe("345px");

    const wakes = chart.wakes();
    touch.dispatchEvent(new Event("change"));
    expect(chart.wakes()).toBe(wakes + 1);
  });
});

test("detaching takes everything away again", () => {
  show(longTrade({ fills: [fill("a", 1, 27633)] }));
  createHand().down(chart.element, 300, STOP);
  createHand().move(300, STOP - 40, chart.element);

  detach();
  const wakes = chart.wakes();
  state.trade.value = tradeOf([], { positions: [positionOf(1)] });

  expect(chart.additions()).toBe(0);
  expect([...chart.root.children]).toEqual([chart.element]);
  expect(chart.isScaleHeld()).toBe(false);
  expect(chart.wakes()).toBe(wakes);
  expect(chart.paint()).toEqual({ drawn: [], labels: [] });
  expect(page.commands).toEqual([]);
});
