// @vitest-environment happy-dom
import { afterEach, beforeEach, describe, expect, test } from "vitest";
import type { ChipKey, Row } from "../../src/orders/rows.ts";
import { createScene, type Scene } from "../../src/orders/scene.ts";
import type { Position, Status } from "../../src/protocol.ts";
import { chosenQuantity } from "../../src/settings.ts";
import * as state from "../../src/state.ts";
import { answerQuestion, CONTRACT, type FakeServer, MES, openPage, positionOf } from "../fake_page.ts";
import { group, leg, longTrade, openGroup, tradeOf, waitingGroup } from "./build.ts";

let page: FakeServer;
let scene: Scene;

beforeEach(() => {
  page = openPage();
  state.status.value = null;
  state.preview.value = state.draftPrice.value = state.draftPair.value = null;
  scene = createScene();
});
afterEach(() => scene.dispose());

const keys = (): readonly string[] => scene.rows.value.map((row) => row.key);
const textOf = ({ amount }: Row): string => (typeof amount === "string" ? amount : amount.value);

function rowOf(key: string): Row {
  const row = scene.rows.value.find((item) => item.key === key);
  if (row === undefined) throw new Error(`no row ${key} among ${keys().join(", ")}`);
  return row;
}

function keyOf(row: string, text: string): ChipKey {
  const found = rowOf(row).keys.find((key) => key.text === text);
  if (found === undefined) throw new Error(`no key ${text} on ${row}`);
  return found;
}

const answered = (): Promise<void> => new Promise((resolve) => setTimeout(resolve));

function marketIs(values: { isOpen?: boolean; isStale?: boolean }): void {
  const market = { isOpen: true, until: 0, isStale: false, ...values };
  state.status.value = { t: "status", feed: "ready", reason: "", markets: { MES: market } } satisfies Status;
}

describe("what is on the chart", () => {
  test("the position with its exits", () => {
    state.trade.value = longTrade();

    expect(keys()).toEqual(["position", "target-11", "stop-12"]);
    expect(rowOf("position")).toMatchObject({ name: "Long 2", price: 27633 });
    expect(rowOf("stop-12")).toMatchObject({ name: "Stop 2", amount: "\u2212$47.50" });
  });

  test("a waiting entry with its risk and the exits that wait for it", () => {
    state.trade.value = tradeOf([waitingGroup()]);

    expect(rowOf("entry-1")).toMatchObject({ name: "Buy stop 1", amount: "risk $21.25" });
    expect(rowOf("stop-3").strokes[0]).toMatchObject({ dash: "dashed", isThin: true });
  });

  test("nothing of another contract, and after a roll only what belongs to the new one", () => {
    const old = { ...openGroup("old", 31), contractId: 7 };
    const held: Position = { ...positionOf(2), contractId: 7 };
    state.trade.value = tradeOf([old, waitingGroup()], { positions: [held] });
    expect(keys()).toEqual(["entry-1", "target-2", "stop-3"]);

    state.market.value = { symbol: "MES", instrument: MES, contract: { ...CONTRACT, id: 7 }, roll: null };

    expect(keys()).toEqual(["position", "target-31", "stop-32"]);
  });

  test("nothing before the page knows what it shows", () => {
    state.trade.value = longTrade();
    state.draftPrice.value = 27600;
    state.preview.value = { side: 1, entry: 27648, stop: 27631, target: 27682 };

    state.market.value = null;

    expect(keys()).toEqual([]);
    expect(scene.tints.value).toEqual([]);
  });

  test("the running result follows the price without building the rows anew", () => {
    state.trade.value = longTrade();
    const before = scene.rows.value;
    expect(textOf(rowOf("position"))).toBe("+$17.50");

    state.lastPrice.value = 27630;

    expect(textOf(rowOf("position"))).toBe("\u2212$7.50");
    expect(scene.rows.value).toBe(before);
  });

  test("another tick size and value", () => {
    const crude = { ...MES, symbol: "MBT", tickSize: 5, decimals: 0, tickValue: 0.5 };
    state.market.value = { symbol: "MBT", instrument: crude, contract: CONTRACT, roll: null };
    state.trade.value = tradeOf([group("b", [leg(5, "stop", 19_000)])], { positions: [positionOf(1, 19_100)] });

    expect(rowOf("stop-5")).toMatchObject({ priceText: "95000", amount: "\u2212$50.00" });
  });

  test("the preview of a key with its areas, only while the pointer is there", () => {
    state.preview.value = { side: 1, entry: 27648, stop: 27631, target: 27682 };

    expect(keys()).toEqual(["preview-entry", "preview-stop", "preview-target"]);
    expect(scene.tints.value.map(({ tone }) => tone)).toEqual(["stop", "target"]);

    state.preview.value = null;
    expect(keys()).toEqual([]);
    expect(scene.tints.value).toEqual([]);
  });
});

describe("cancelling a line", () => {
  test("sends all its orders once, however often the key is pressed", async () => {
    state.trade.value = tradeOf([waitingGroup("a", 1), waitingGroup("b", 5)]);

    keyOf("entry-1", "×").press();
    keyOf("entry-1", "×").press();

    expect(page.commands).toEqual([{ c: "cancel", orderIds: [1, 5], force: false }]);
    expect(keyOf("entry-1", "×").isOff).toBe(true);
    await answered();
    expect(keyOf("entry-1", "×").isOff).toBe(false);
  });

  test("the stop of an open position only after a question", async () => {
    state.trade.value = longTrade();

    keyOf("stop-12", "×").press();
    expect(page.commands).toEqual([]);
    answerQuestion(true);
    await answered();

    expect(page.commands).toEqual([{ c: "cancel", orderIds: [12], force: true }]);
  });
});

describe("without a connection", () => {
  test.each([
    ["the page has lost the server", () => void (state.connection.value = "lost")],
    ["the desk has lost the gateway", () => void (state.trade.value = longTrade({ link: "down" }))],
  ])("the lines stay but nobody can move or cancel them: %s", (_, breaks) => {
    state.trade.value = longTrade();

    breaks();

    expect(keys()).toEqual(["position", "target-11", "stop-12"]);
    expect(rowOf("stop-12").grip).toBeNull();
    expect(keyOf("stop-12", "×").isOff).toBe(true);
  });
});

describe("a price the trader is choosing", () => {
  test("offers the two orders that are possible there and changes their names with the market", () => {
    state.draftPrice.value = 27600;
    expect(rowOf("draft").keys.map(({ text }) => text)).toEqual(["Buy limit 1", "Sell stop 1", "×"]);

    state.lastPrice.value = 27590;

    expect(rowOf("draft").keys.map(({ text }) => text)).toEqual(["Buy stop 1", "Sell limit 1", "×"]);
  });

  test("sends what the key says and gives way to the order", async () => {
    state.draftPrice.value = 27600;
    chosenQuantity.value = 2;

    keyOf("draft", "Buy limit 2").press();
    expect(rowOf("draft").state).toBe("pending");
    expect(keyOf("draft", "Sell stop 2").isOff).toBe(true);
    await answered();

    expect(page.commands).toMatchObject([{ c: "at", side: 1, type: "LMT", price: 27600, quantity: 2, position: 0 }]);
    expect(state.draftPrice.value).toBeNull();
  });

  test("a key does what it said when it went down, also when the market has crossed the price since", () => {
    state.draftPrice.value = 27600;
    const pressed = keyOf("draft", "Buy limit 1");

    state.lastPrice.value = 27590;
    pressed.press();

    expect(page.commands).toMatchObject([{ side: 1, type: "LMT", price: 27600 }]);
  });

  test("stays after a refusal", async () => {
    state.draftPrice.value = 27600;
    page.answer = { ok: false, code: "limit", text: "Too many contracts." };

    keyOf("draft", "Sell stop 1").press();
    await answered();

    expect(state.draftPrice.value).toBe(27600);
    expect(rowOf("draft").state).toBe("calm");
    expect(state.toasts.value.map(({ text }) => text)).toEqual(["Too many contracts."]);
  });

  test("does not remove a price that was chosen while the order was on its way", async () => {
    state.draftPrice.value = 27600;

    keyOf("draft", "Buy limit 1").press();
    state.draftPrice.value = 27590;
    await answered();

    expect(state.draftPrice.value).toBe(27590);
  });

  test("follows the hand, returns when the drag is cancelled and does not come back once it is gone", () => {
    state.draftPrice.value = 27600;
    const { grip } = rowOf("draft");

    grip?.move(27612);
    expect(state.draftPrice.value).toBe(27612);
    grip?.cancel();
    expect(state.draftPrice.value).toBe(27600);

    state.draftPrice.value = null;
    grip?.cancel();
    expect(state.draftPrice.value).toBeNull();
  });

  test("goes away with its key", () => {
    state.draftPrice.value = 27600;

    keyOf("draft", "×").press();

    expect(keys()).toEqual([]);
  });

  test.each([
    ["Not connected to the server.", () => void (state.connection.value = "lost")],
    ["Orders are not connected.", () => void (state.trade.value = longTrade({ link: "connecting" }))],
    ["Orders are not connected.", () => void (state.trade.value = null)],
    ["The market is closed.", () => marketIs({ isOpen: false })],
    ["There are no new prices.", () => marketIs({ isStale: true })],
    ["There is no finished bar yet.", () => void (state.pad.value = null)],
  ])("sends nothing while it cannot be traded and says why: %s", (why, breaks) => {
    state.draftPrice.value = 27600;

    breaks();

    expect(keyOf("draft", "Buy limit 1")).toMatchObject({ isOff: true, title: why });
    expect(keyOf("draft", "×").isOff).toBe(false);
  });

  test("the reason for a blocked day comes from the server", () => {
    const { day } = longTrade();
    state.trade.value = tradeOf([], { day: { ...day, blocked: "Three losing trades today." } });
    state.draftPrice.value = 27600;

    expect(keyOf("draft", "Buy limit 1").title).toBe("Three losing trades today.");
  });
});

describe("a breakout pair", () => {
  beforeEach(() => {
    state.draftPair.value = { upper: 27650, lower: 27630 };
  });

  test("has a line for each price and one key for both", async () => {
    expect(keys()).toEqual(["pair-upper", "pair-lower"]);

    keyOf("pair-upper", "Set both").press();
    await answered();

    expect(page.commands).toMatchObject([{ c: "pair", upper: 27650, lower: 27630, quantity: 1 }]);
    expect(state.draftPair.value).toBeNull();
  });

  test("the two lines cannot be pulled past each other", () => {
    rowOf("pair-upper").grip?.move(27620);
    expect(state.draftPair.value).toEqual({ upper: 27631, lower: 27630 });

    rowOf("pair-lower").grip?.move(27700);
    expect(state.draftPair.value).toEqual({ upper: 27631, lower: 27630 });
  });

  test("a cancelled drag puts back the line that was pulled", () => {
    const { grip } = rowOf("pair-lower");

    grip?.move(27610);
    grip?.cancel();

    expect(state.draftPair.value).toEqual({ upper: 27650, lower: 27630 });
  });

  test("a drag that ends after the lines are gone leaves them away", () => {
    const { grip } = rowOf("pair-upper");
    state.draftPair.value = null;

    grip?.move(27660);
    grip?.cancel();

    expect(state.draftPair.value).toBeNull();
  });

  test("is not offered with an open position", () => {
    state.trade.value = longTrade();

    expect(keyOf("pair-upper", "Set both")).toMatchObject({ isOff: true, title: "Only possible without a position." });
  });

  test.each([27650, 27660, 27630])("is not offered when the market has reached one of the prices: %s", (price) => {
    state.lastPrice.value = price;

    expect(keyOf("pair-upper", "Set both")).toMatchObject({ isOff: true, title: "The market has already left this range." });
  });
});
