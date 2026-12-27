// @vitest-environment happy-dom
import { afterEach, beforeEach, describe, expect, test } from "vitest";
import type { Row } from "../../src/orders/rows.ts";
import type { Group } from "../../src/protocol.ts";
import * as state from "../../src/state.ts";
import { answerQuestion, positionOf } from "../fake_page.ts";
import { group, leg, longTrade, openGroup, tradeOf, waitingGroup } from "./build.ts";
import { answered, openView, type View } from "./view.ts";

let view: View;

beforeEach(() => {
  view = openView();
  state.trade.value = longTrade(); // target at 27671, stop at 27614, the market at 27640
});
afterEach(() => view.scene.dispose());

function gripOf(key: string): NonNullable<Row["grip"]> {
  const { grip } = view.rowOf(key);
  if (grip === null) throw new Error(`${key} cannot be pulled`);
  return grip;
}

const pull = (key: string, ...prices: readonly number[]): NonNullable<Row["grip"]> => {
  const grip = gripOf(key);
  for (const price of prices) grip.move(price);
  return grip;
};
const moves = (): readonly unknown[] => view.page.commands.map((command) => (command.c === "move" ? command.price : command.c));
const heard = (): readonly string[] => state.toasts.value.map(({ text }) => text);
const twoStops = (first: number, second: number): readonly Group[] => [
  group("a", [leg(12, "stop", first)]),
  group("b", [leg(22, "stop", second)]),
];

describe("while a line is in the hand", () => {
  test("it shows the price under the pointer and what that would mean, and nothing is sent", () => {
    pull("stop-12", 27616, 27620);

    expect(view.rowOf("stop-12")).toMatchObject({ price: 27620, state: "hand", isPriceShown: true, amount: "\u2212$32.50" });
    expect(view.rowOf("stop-12").strokes.map(({ price }) => price)).toEqual([27614, 27620]);
    expect(view.page.commands).toEqual([]);
  });

  test("a new state of the server does not move it", () => {
    pull("stop-12", 27620);

    state.trade.value = longTrade({ groups: [group("o", [leg(11, "target", 27675), leg(12, "stop", 27617, { quantity: 2 })])] });

    expect(view.rowOf("stop-12")).toMatchObject({ price: 27620, state: "hand" });
    expect(view.rowOf("target-11").price).toBe(27675);
  });

  test("the market can make its place a wrong one", () => {
    pull("target-11", 27650);
    expect(view.rowOf("target-11").state).toBe("hand");

    state.bid.value = state.lastPrice.value = 27651;

    expect(view.rowOf("target-11")).toMatchObject({ state: "wrong" });
  });

  test("its key and its place among the rows stay when the server joins it with another line", async () => {
    state.trade.value = tradeOf(twoStops(27610, 27614), { positions: [positionOf(2)] });
    const grip = pull("stop-22", 27620);

    state.trade.value = tradeOf(twoStops(27614, 27614), { positions: [positionOf(2)] });
    expect(view.scene.rows.value.map(({ key }) => key)).toEqual(["position", "stop-22"]);
    grip.drop();
    await answered();

    expect(view.page.commands).toEqual([{ c: "move", orderIds: [12, 22], price: 27620 }]);
  });
});

describe("letting go", () => {
  test("sends the price that was shown, once, and keeps showing it until the server does", async () => {
    pull("stop-12", 27616, 27620).drop();
    expect(view.rowOf("stop-12")).toMatchObject({ price: 27620, state: "pending" });
    await answered();

    expect(view.page.commands).toEqual([{ c: "move", orderIds: [12], price: 27620 }]);
    expect(view.rowOf("stop-12")).toMatchObject({ price: 27620, state: "pending" });

    const [target] = openGroup().legs;
    state.trade.value = longTrade({ groups: [group("o", [target ?? leg(11, "target", 27671), leg(12, "stop", 27620, { quantity: 2 })])] });
    expect(view.rowOf("stop-12")).toMatchObject({ price: 27620, state: "calm" });
    expect(view.rowOf("stop-12").strokes).toHaveLength(1);
  });

  test("is still shown when the order meets another one at its old price before the server knows of it", () => {
    const [entry, target, stop] = waitingGroup().legs;
    if (entry === undefined || target === undefined || stop === undefined) throw new Error("no trade");
    state.trade.value = longTrade({ groups: [openGroup(), group("w", [entry, target, { ...stop, price: 27614 }], { open: 0 })] });
    pull("stop-3", 27620).drop();

    const filled = group("w", [{ ...target, status: "working" }, { ...stop, price: 27614, status: "working" }]);
    state.trade.value = longTrade({ groups: [openGroup(), filled], positions: [positionOf(3)] });

    expect(view.rowOf("stop-12")).toMatchObject({ name: "Stop 2", price: 27614, state: "calm" });
    expect(view.rowOf("stop-3")).toMatchObject({ name: "Stop 1", price: 27620, state: "pending" });
  });

  test("where the line was sends nothing", async () => {
    pull("stop-12", 27620, 27614).drop();
    await answered();

    expect(view.page.commands).toEqual([]);
    expect(view.rowOf("stop-12")).toMatchObject({ state: "calm" });
  });

  test("without a move sends nothing", async () => {
    gripOf("stop-12").drop();
    await answered();

    expect(view.page.commands).toEqual([]);
  });

  test("on the wrong side of the market sends nothing and says why", async () => {
    pull("stop-12", 27645).drop();
    await answered();

    expect(view.page.commands).toEqual([]);
    expect(heard()).toEqual(["The stop must stay below the market. To get out now, use Close."]);
    expect(view.rowOf("stop-12")).toMatchObject({ price: 27614, state: "calm" });
  });

  test("after a refusal the line is where it was, and the trader has heard why", async () => {
    view.page.answer = { ok: false, code: "gone", text: "The order is no longer there." };

    pull("stop-12", 27620).drop();
    await answered();

    expect(view.rowOf("stop-12")).toMatchObject({ price: 27614, state: "calm" });
    expect(heard()).toEqual(["The order is no longer there."]);
  });

  test("a stop that would protect less has to be confirmed: no leaves it where it was", async () => {
    pull("stop-12", 27600).drop();
    expect(view.page.commands).toEqual([]);
    expect(view.rowOf("stop-12")).toMatchObject({ price: 27600, state: "pending" });

    answerQuestion(false);
    await answered();

    expect(view.page.commands).toEqual([]);
    expect(view.rowOf("stop-12")).toMatchObject({ price: 27614, state: "calm" });
  });

  test("a stop that would protect less has to be confirmed: yes sends it", async () => {
    pull("stop-12", 27600).drop();

    answerQuestion(true);
    await answered();

    expect(moves()).toEqual([27600]);
  });

  test("a stop that was split is measured by the order that protects best", async () => {
    state.trade.value = tradeOf(twoStops(27614, 27614), { positions: [positionOf(2)] });
    const grip = pull("stop-12", 27616);

    state.trade.value = tradeOf(twoStops(27614, 27618), { positions: [positionOf(2)] });
    grip.drop();
    expect(view.page.commands).toEqual([]);
    answerQuestion(true);
    await answered();

    expect(view.page.commands).toEqual([{ c: "move", orderIds: [12, 22], price: 27616 }]);
  });

  test("of split orders at the price of only one of them moves the other one too", async () => {
    state.trade.value = tradeOf(twoStops(27614, 27614), { positions: [positionOf(2)] });
    const grip = pull("stop-12", 27620);

    state.trade.value = tradeOf(twoStops(27620, 27614), { positions: [positionOf(2)] });
    grip.drop();
    await answered();

    expect(view.page.commands).toEqual([{ c: "move", orderIds: [12, 22], price: 27620 }]);
  });
});

describe("the same line twice in a row", () => {
  test("the last price counts", async () => {
    pull("stop-12", 27620).drop();
    pull("stop-12", 27625).drop();
    await answered();

    expect(moves()).toEqual([27620, 27625]);
    expect(view.rowOf("stop-12").price).toBe(27625);
  });

  test("back to the confirmed price is sent as well, although the server does not show the first wish yet", async () => {
    pull("stop-12", 27620).drop();
    pull("stop-12", 27614).drop();
    await answered();

    expect(moves()).toEqual([27620, 27614]);
  });

  test("to the price it is on its way to sends nothing and keeps showing it", async () => {
    pull("stop-12", 27620).drop();
    pull("stop-12", 27625, 27620).drop();
    expect(view.rowOf("stop-12")).toMatchObject({ price: 27620, state: "pending" });
    await answered();

    expect(moves()).toEqual([27620]);
    expect(view.rowOf("stop-12").price).toBe(27620);
  });

  test("to the price the broker has been asked for sends nothing", async () => {
    const legs = [leg(12, "stop", 27614, { quantity: 2, asked: 27620 })];
    state.trade.value = longTrade({ groups: [group("o", legs)] });

    pull("stop-12", 27625, 27620).drop();
    await answered();

    expect(view.page.commands).toEqual([]);
    expect(view.rowOf("stop-12")).toMatchObject({ price: 27620, state: "pending" });
  });
});

describe("giving up", () => {
  test("puts the line back and sends nothing", async () => {
    pull("stop-12", 27620).cancel();
    await answered();

    expect(view.rowOf("stop-12")).toMatchObject({ price: 27614, state: "calm" });
    expect(view.page.commands).toEqual([]);
  });

  test("an order that was filled in the hand is gone, and letting go sends nothing", async () => {
    const grip = pull("stop-12", 27620);

    state.trade.value = tradeOf([]);
    expect(view.scene.rows.value).toEqual([]);
    grip.drop();
    await answered();

    expect(view.page.commands).toEqual([]);
  });

  test("an order that is being cancelled lets go of the hand", async () => {
    const grip = pull("stop-12", 27620);

    state.trade.value = longTrade({ groups: [group("o", [leg(12, "stop", 27614, { status: "cancelling" })])] });
    expect(view.rowOf("stop-12")).toMatchObject({ grip: null, price: 27614 });
    grip.drop();
    await answered();

    expect(view.page.commands).toEqual([]);
  });
});

test("a position that begins to be closed takes its lines out of the hand", async () => {
  const grip = pull("stop-12", 27620);

  state.trade.value = longTrade({ groups: [{ ...openGroup(), isClosing: true }] });
  expect(view.rowOf("stop-12").grip).toBeNull();
  grip.cancel(); // as the pointer does with a row that cannot be held any more
  await answered();

  expect(view.rowOf("stop-12")).toMatchObject({ price: 27614, state: "calm" });
  expect(view.page.commands).toEqual([]);
});

test("an entry moves with the orders that wait behind it in mind", async () => {
  state.trade.value = tradeOf([waitingGroup()]);

  pull("entry-1", 27631);
  expect(view.rowOf("entry-1")).toMatchObject({ state: "wrong", hint: "The entry must stay above its stop." });

  pull("entry-1", 27650).drop();
  await answered();
  expect(moves()).toEqual([27650]);
});
