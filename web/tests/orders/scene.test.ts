// @vitest-environment happy-dom
import { afterEach, beforeEach, describe, expect, test } from "vitest";
import type { Row } from "../../src/orders/rows.ts";
import type { Position } from "../../src/protocol.ts";
import { chosenQuantity, isReversing } from "../../src/settings.ts";
import * as state from "../../src/state.ts";
import { answerQuestion, CONTRACT, MES, positionOf } from "../fake_page.ts";
import { group, leg, longTrade, openGroup, tradeOf, waitingGroup } from "./build.ts";
import { answered, openView, type View } from "./view.ts";

let view: View;

beforeEach(() => {
  view = openView();
});
afterEach(() => view.scene.dispose());

const textOf = ({ amount }: Row): string => (typeof amount === "string" ? amount : amount.value);

describe("what is on the chart", () => {
  test("the position with its exits", () => {
    state.trade.value = longTrade();

    expect(view.keys()).toEqual(["position", "target-11", "stop-12"]);
    expect(view.rowOf("position")).toMatchObject({ name: "Long 2", price: 27633 });
    expect(view.rowOf("stop-12")).toMatchObject({ name: "Stop 2", amount: "\u2212$47.50" });
  });

  test("a waiting entry with its risk and the exits that wait for it", () => {
    state.trade.value = tradeOf([waitingGroup()]);

    expect(view.rowOf("entry-1")).toMatchObject({ name: "Buy stop 1", amount: "risk $21.25" });
    expect(view.rowOf("stop-3").strokes[0]).toMatchObject({ dash: "dashed", isThin: true });
  });

  test("nothing of another contract, and after a roll only what belongs to the new one", () => {
    const old = { ...openGroup("old", 31), contractId: 7 };
    const held: Position = { ...positionOf(2), contractId: 7 };
    state.trade.value = tradeOf([old, waitingGroup()], { positions: [held] });
    expect(view.keys()).toEqual(["entry-1", "target-2", "stop-3"]);

    state.market.value = { symbol: "MES", instrument: MES, contract: { ...CONTRACT, id: 7 }, roll: null };

    expect(view.keys()).toEqual(["position", "target-31", "stop-32"]);
  });

  test("nothing before the page knows what it shows", () => {
    state.trade.value = longTrade();
    state.draftPrice.value = 27600;
    state.preview.value = { side: 1, entry: 27648, stop: 27631, target: 27682, quantity: 1, isReversing: false };

    state.market.value = null;

    expect(view.keys()).toEqual([]);
    expect(view.scene.tints.value).toEqual([]);
  });

  test("the running result follows the price without building the rows anew", () => {
    state.trade.value = longTrade();
    state.draftPrice.value = 27600;
    const before = view.scene.rows.value;
    expect(textOf(view.rowOf("position"))).toBe("+$17.50");

    state.lastPrice.value = 27630;

    expect(textOf(view.rowOf("position"))).toBe("\u2212$7.50");
    expect(view.scene.rows.value).toBe(before);
  });

  test("another tick size and value", () => {
    const bitcoin = { ...MES, symbol: "MBT", tickSize: 5, decimals: 0, tickValue: 0.5 };
    state.market.value = { symbol: "MBT", instrument: bitcoin, contract: CONTRACT, roll: null };
    state.trade.value = tradeOf([group("b", [leg(5, "stop", 19_000)])], { positions: [positionOf(1, 19_100)] });

    expect(view.rowOf("stop-5")).toMatchObject({ priceText: "95000", amount: "\u2212$50.00" });
  });

  test("the preview of a key with its areas, only while the pointer is there", () => {
    state.preview.value = { side: 1, entry: 27648, stop: 27631, target: 27682, quantity: 1, isReversing: false };

    expect(view.keys()).toEqual(["preview-entry", "preview-stop", "preview-target"]);
    expect(view.scene.tints.value.map(({ tone }) => tone)).toEqual(["stop", "target"]);

    state.preview.value = null;
    expect(view.keys()).toEqual([]);
    expect(view.scene.tints.value).toEqual([]);
  });

  test("the preview tells what its key would send, not what the switches of the page say", () => {
    state.trade.value = longTrade();
    chosenQuantity.value = { paper: 5 };
    isReversing.value = false;

    state.preview.value = { side: -1, entry: 27631, stop: 27648, target: 27597, quantity: 1, isReversing: true };

    expect(view.rowOf("preview-entry").name).toBe("Reverse");
    expect(view.rowOf("preview-stop").amount).toBe("\u2212$21.25");
    expect(view.scene.tints.value.map(({ tone }) => tone)).toEqual(["stop", "target"]);
  });
});

describe("cancelling a line", () => {
  test("sends all its orders once, however often the key is pressed", async () => {
    state.trade.value = tradeOf([waitingGroup("a", 1), waitingGroup("b", 5)]);

    view.keyOf("entry-1", "×").press();
    view.keyOf("entry-1", "×").press();

    expect(view.page.commands).toEqual([{ c: "cancel", orderIds: [1, 5], force: false }]);
    expect(view.keyOf("entry-1", "×").obstacle).toBe("Waiting for the server.");
    await answered();
    expect(view.keyOf("entry-1", "×").obstacle).toBe("");
  });

  test("the stop of an open position only after a question", async () => {
    state.trade.value = longTrade();

    view.keyOf("stop-12", "×").press();
    expect(view.page.commands).toEqual([]);
    answerQuestion(true);
    await answered();

    expect(view.page.commands).toEqual([{ c: "cancel", orderIds: [12], force: true }]);
  });
});

describe("without a connection", () => {
  test.each([
    ["Not connected to the server.", () => void (state.connection.value = "lost")],
    ["Orders are not connected.", () => void (state.trade.value = longTrade({ link: "down" }))],
  ])("the lines stay but nobody can move or cancel them: %s", (why, breaks) => {
    state.trade.value = longTrade();

    breaks();

    expect(view.keys()).toEqual(["position", "target-11", "stop-12"]);
    expect(view.rowOf("stop-12").grip).toBeNull();
    expect(view.keyOf("stop-12", "×").obstacle).toBe(why);
  });
});
