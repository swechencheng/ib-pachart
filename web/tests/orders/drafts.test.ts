// @vitest-environment happy-dom
import { afterEach, beforeEach, describe, expect, test } from "vitest";
import type { Status } from "../../src/protocol.ts";
import { chosenQuantity, isReversing } from "../../src/settings.ts";
import * as state from "../../src/state.ts";
import { NASDAQ, positionOf } from "../fake_page.ts";
import { group, leg, longTrade, openGroup, reversal, tradeOf, waitingGroup } from "./build.ts";
import { answered, openView, type View } from "./view.ts";

let view: View;

beforeEach(() => {
  view = openView();
});
afterEach(() => view.scene.dispose());

function marketIs(values: { isOpen?: boolean; isStale?: boolean }): void {
  const market = { isOpen: true, until: 0, isStale: false, ...values };
  state.status.value = { t: "status", feed: "ready", reason: "", markets: { MES: market } } satisfies Status;
}

describe("a price the trader is choosing", () => {
  test("offers the two orders that are possible there and changes their names with the market", () => {
    state.draftPrice.value = 27600;
    expect(view.rowOf("draft").keys.map(({ text }) => text)).toEqual(["Buy limit 1", "Sell stop 1", "×"]);

    state.lastPrice.value = 27590;

    expect(view.rowOf("draft").keys.map(({ text }) => text)).toEqual(["Buy stop 1", "Sell limit 1", "×"]);
  });

  test("sends what the key says and gives way to the order", async () => {
    state.draftPrice.value = 27600;
    chosenQuantity.value = { paper: 2 };

    view.keyOf("draft", "Buy limit 2").press();
    expect(view.rowOf("draft").state).toBe("pending");
    expect(view.keyOf("draft", "Sell stop 2").obstacle).toBe("Waiting for the server.");
    await answered();

    expect(view.page.commands).toMatchObject([{ c: "at", side: 1, type: "LMT", price: 27600, quantity: 2, position: 0 }]);
    expect(state.draftPrice.value).toBeNull();
  });

  test("a key does what it said when it went down, also when the market has crossed the price since", () => {
    state.draftPrice.value = 27600;
    const pressed = view.keyOf("draft", "Buy limit 1");

    state.lastPrice.value = 27590;
    pressed.press();

    expect(view.page.commands).toMatchObject([{ side: 1, type: "LMT", price: 27600 }]);
  });

  test("is not offered as a limit when the quote has moved far beyond it since the last trade", () => {
    const why = (): readonly string[] => view.rowOf("draft").keys.slice(0, 2).map(({ obstacle }) => obstacle);
    state.draftPrice.value = 27635; // the last trade was at 27640
    state.ask.value = 27631;
    expect(why()).toEqual(["", ""]);

    state.ask.value = 27630;
    expect(why()).toEqual(["The limit lies 1.25 beyond the market.", ""]);

    state.draftPrice.value = 27645;
    state.bid.value = 27650;
    expect(why()).toEqual(["", "The limit lies 1.25 beyond the market."]);
  });

  test("may lie further beyond the quote in the Nasdaq, which moves faster", () => {
    const why = (): string | undefined => view.rowOf("draft").keys[0]?.obstacle;
    state.market.value = NASDAQ;
    state.draftPrice.value = 27635;
    state.ask.value = 27619;
    expect(why()).toBe("");

    state.ask.value = 27618;

    expect(why()).toBe("The limit lies 4.25 beyond the market.");
  });

  test("stays after a refusal", async () => {
    state.draftPrice.value = 27600;
    view.page.answer = { ok: false, code: "limit", text: "Too many contracts." };

    view.keyOf("draft", "Sell stop 1").press();
    await answered();

    expect(state.draftPrice.value).toBe(27600);
    expect(view.rowOf("draft").state).toBe("calm");
    expect(state.toasts.value.map(({ text }) => text)).toEqual(["Too many contracts."]);
  });

  test("does not remove a price that was chosen while the order was on its way", async () => {
    state.draftPrice.value = 27600;

    view.keyOf("draft", "Buy limit 1").press();
    state.draftPrice.value = 27590;
    await answered();

    expect(state.draftPrice.value).toBe(27590);
  });

  test("follows the hand, returns when the drag is cancelled and does not come back once it is gone", () => {
    state.draftPrice.value = 27600;
    const { grip } = view.rowOf("draft");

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

    view.keyOf("draft", "×").press();

    expect(view.keys()).toEqual([]);
  });

  test.each([
    ["Not connected to the server.", () => void (state.connection.value = "lost")],
    ["Orders are not connected.", () => void (state.trade.value = longTrade({ link: "connecting" }))],
    ["Orders are not connected.", () => void (state.trade.value = null)],
    ["The market is closed.", () => marketIs({ isOpen: false })],
    ["There are no new prices.", () => marketIs({ isStale: true })],
    ["There are no live prices.", () => void (state.status.value = { t: "status", feed: "down", reason: "", markets: {} })],
    ["There is no finished bar yet.", () => void (state.pad.value = null)],
  ])("sends nothing while it cannot be traded and says why: %s", (why, breaks) => {
    state.draftPrice.value = 27600;

    breaks();

    expect(view.rowOf("draft").keys.map(({ obstacle }) => obstacle)).toEqual([why, why, ""]);
  });

  test("the reason for a blocked day comes from the server", () => {
    const { day } = longTrade();
    state.trade.value = tradeOf([], { day: { ...day, blocked: "Three losing trades today." } });
    state.draftPrice.value = 27600;

    expect(view.keyOf("draft", "Buy limit 1").obstacle).toBe("Three losing trades today.");
  });
});

describe("a price that is chosen while a position is open", () => {
  const AGAINST_PROFIT = "To take profit there, move the target.";
  const offers = (): readonly (readonly [string, string])[] => view.rowOf("draft").keys.slice(0, 2).map(({ text, obstacle }) => [text, obstacle]);

  beforeEach(() => {
    state.trade.value = longTrade();
    state.draftPrice.value = 27620; // below the market at 27640
  });

  test("below the market is the place for more contracts or for the stop of all", async () => {
    expect(offers()).toEqual([["Buy limit 1", ""], ["Exit at stop", ""]]);

    view.keyOf("draft", "Exit at stop").press();
    await answered();

    expect(view.page.commands).toMatchObject([{ c: "at", side: -1, type: "STP", price: 27620, position: 2, reverse: false }]);
    expect(state.draftPrice.value).toBeNull();
  });

  test("above it profit is taken with the target, not with an order of its own", () => {
    state.draftPrice.value = 27660;

    expect(offers()).toEqual([["Buy stop 1", ""], ["Set target", AGAINST_PROFIT]]);
  });

  test("a position without a target gets one there, also when other orders shall turn it round", async () => {
    const { groups } = longTrade();
    const bare = groups.map((group) => ({ ...group, legs: group.legs.filter(({ role }) => role !== "target") }));
    state.trade.value = { ...longTrade(), groups: bare };
    state.draftPrice.value = 27660;
    isReversing.value = true;
    expect(offers()).toEqual([["Buy stop 1", ""], ["Set target", ""]]);

    view.keyOf("draft", "Set target").press();
    await answered();

    expect(view.page.commands).toMatchObject([{ c: "at", side: -1, type: "LMT", price: 27660, position: 2 }]);
    expect(state.draftPrice.value).toBeNull();
  });

  test("a short position is mirrored", () => {
    state.trade.value = tradeOf([], { positions: [positionOf(-1)] });

    expect(offers()).toEqual([["Set target", AGAINST_PROFIT], ["Sell stop 1", ""]]);
  });

  test("can turn the position around when the ticket says so", async () => {
    isReversing.value = true;

    view.keyOf("draft", "Reverse at stop").press();
    await answered();

    expect(view.page.commands).toMatchObject([{ side: -1, type: "STP", position: 2, reverse: true }]);
    state.draftPrice.value = 27660;
    expect(offers()).toEqual([["Buy stop 1", ""], ["Set target", AGAINST_PROFIT]]);
  });

  test.each([
    [27610, "The stop at 6903.50 comes first.", "The stop is already at 6903.50."],
    [27614, "The stop at 6903.50 comes first.", "The stop is already at 6903.50."],
    [27615, "", ""],
    [27670, "", AGAINST_PROFIT],
    [27671, "The target at 6917.75 comes first.", AGAINST_PROFIT],
  ])("what the position has already comes before an order beyond it: %s", (price, toAdd, toExit) => {
    state.draftPrice.value = price;

    expect(offers().map(([, why]) => why)).toEqual([toAdd, toExit]);
  });

  test("is not turned around behind its stop, nor by a second order", () => {
    const why = (): string => view.keyOf("draft", "Reverse at stop").obstacle;
    isReversing.value = true;
    expect(why()).toBe("");

    state.draftPrice.value = 27610;
    expect(why()).toBe("The stop at 6903.50 comes first.");
    state.trade.value = longTrade({ groups: [openGroup(), reversal(27614)] });
    state.draftPrice.value = 27620;
    expect(why()).toBe("A reversal is already waiting.");
  });

  test("more contracts than the account allows are not offered", () => {
    chosenQuantity.value = { paper: 4 };

    expect(offers()).toEqual([["Buy limit 4", "That would be 6 contracts, the limit is 5."], ["Exit at stop", ""]]);
  });

  test("the limit counts the contracts of all symbols, also those of an older contract", () => {
    const more = openGroup("x", 21, 3);
    const obstacle = (): string => view.keyOf("draft", "Buy limit 1").obstacle;

    state.trade.value = longTrade({ groups: [openGroup(), { ...more, open: 2, contractId: 7 }] });
    expect(obstacle()).toBe("");
    state.trade.value = longTrade({ groups: [openGroup(), { ...more, contractId: 7 }] });
    expect(obstacle()).toBe("That would be 6 contracts, the limit is 5.");
    state.trade.value = longTrade({ groups: [openGroup(), { ...more, symbol: "MBT", contractId: 7 }] });
    expect(obstacle()).toBe("6 contracts in all symbols, the limit is 5.");
  });

  test("the limits of the day bar new trades, never the way out", () => {
    const { day } = longTrade();
    const blocked = "Three losing trades today.";
    state.trade.value = longTrade({ day: { ...day, blocked } });

    expect(offers()).toEqual([["Buy limit 1", blocked], ["Exit at stop", ""]]);
    isReversing.value = true;
    expect(offers()).toEqual([["Buy limit 1", blocked], ["Reverse at stop", blocked]]);
  });

  test("offers nothing any more once the position is being closed", () => {
    state.trade.value = longTrade({ groups: [{ ...openGroup(), isClosing: true }] });

    const why = "The position is being closed.";
    expect(offers()).toEqual([["Buy limit 1", why], ["Exit at stop", why]]);
  });

  test("offers the way out of the rest while a part of the position is being closed", () => {
    state.trade.value = longTrade({ groups: [{ ...openGroup(), isShrinking: true }] });

    expect(offers()).toEqual([["Buy limit 1", "A part of the position is being closed."], ["Exit at stop", ""]]);
  });
});

describe("a breakout pair", () => {
  beforeEach(() => {
    state.draftPair.value = { upper: 27650, lower: 27630 };
  });

  test("has a line for each price and one key for both", async () => {
    expect(view.keys()).toEqual(["pair-upper", "pair-lower"]);

    view.keyOf("pair-upper", "Set both").press();
    await answered();

    expect(view.page.commands).toMatchObject([{ c: "pair", upper: 27650, lower: 27630, quantity: 1 }]);
    expect(state.draftPair.value).toBeNull();
  });

  test("stays after a refusal", async () => {
    view.page.answer = { ok: false, code: "limit", text: "Too many contracts." };

    view.keyOf("pair-upper", "Set both").press();
    expect(view.rowOf("pair-lower").state).toBe("pending");
    await answered();

    expect(state.draftPair.value).toEqual({ upper: 27650, lower: 27630 });
    expect(view.rowOf("pair-lower").state).toBe("calm");
  });

  test("keeps the lines that were moved while the orders were on their way", async () => {
    view.keyOf("pair-upper", "Set both").press();
    view.rowOf("pair-upper").grip?.move(27655);
    await answered();

    expect(state.draftPair.value).toEqual({ upper: 27655, lower: 27630 });
  });

  test("goes away with its key", () => {
    view.keyOf("pair-upper", "×").press();

    expect(view.keys()).toEqual([]);
  });

  test("the two lines cannot be pulled past each other", () => {
    view.rowOf("pair-upper").grip?.move(27620);
    expect(state.draftPair.value).toEqual({ upper: 27631, lower: 27630 });

    view.rowOf("pair-lower").grip?.move(27700);
    expect(state.draftPair.value).toEqual({ upper: 27631, lower: 27630 });
  });

  test("a cancelled drag puts back the line that was pulled", () => {
    const { grip } = view.rowOf("pair-lower");

    grip?.move(27610);
    grip?.cancel();

    expect(state.draftPair.value).toEqual({ upper: 27650, lower: 27630 });
  });

  test("a drag that ends after the lines are gone leaves them away", () => {
    const { grip } = view.rowOf("pair-upper");
    state.draftPair.value = null;

    grip?.move(27660);
    grip?.cancel();

    expect(state.draftPair.value).toBeNull();
  });

  test("counts for the limit of contracts like every other entry", () => {
    state.trade.value = tradeOf([{ ...openGroup("n", 31, 5), symbol: "NQ", contractId: 22 }]);

    expect(view.keyOf("pair-upper", "Set both").obstacle).toBe("6 contracts in all symbols, the limit is 5.");
  });

  test.each([1, -1] as const)("a position that is left in an older contract counts with the order on its side: %s", (side) => {
    state.trade.value = tradeOf([{ ...openGroup("o", 31, 5), side, contractId: 7 }]);

    expect(view.keyOf("pair-upper", "Set both").obstacle).toBe("That would be 6 contracts, the limit is 5.");
  });

  test("is not offered while two trades are open against each other, although they add up to no position", () => {
    state.trade.value = tradeOf([openGroup(), { ...openGroup("s", 21), side: -1 }]);

    expect(view.keyOf("pair-upper", "Set both").obstacle).toBe("Two opposite trades are open. Close them first.");
  });

  test("is not offered with an open position, nor without a connection, which is said first", () => {
    state.trade.value = longTrade();
    expect(view.keyOf("pair-upper", "Set both").obstacle).toBe("Only possible without a position.");

    state.trade.value = longTrade({ link: "down" });
    expect(view.keyOf("pair-upper", "Set both").obstacle).toBe("Orders are not connected.");
  });

  test("is not offered while another entry waits, the exits of a trade are none", () => {
    state.trade.value = tradeOf([waitingGroup()]);
    expect(view.keyOf("pair-upper", "Set both").obstacle).toBe("Only possible while no other entry waits.");

    state.trade.value = tradeOf([{ ...waitingGroup(), contractId: 7 }]);
    expect(view.keyOf("pair-upper", "Set both").obstacle).toBe("");

    state.trade.value = tradeOf([group("o", [leg(12, "stop", 27614)], { open: 0 })]);
    expect(view.keyOf("pair-upper", "Set both").obstacle).toBe("");
  });

  test.each([27650, 27660, 27630])("is not offered when the market has reached one of the prices: %s", (price) => {
    state.lastPrice.value = price;

    expect(view.keyOf("pair-upper", "Set both").obstacle).toBe("The market has already left this range.");
  });

  test.each([
    { upper: 27630, lower: 27650 },
    { upper: 27640, lower: 27640 },
  ])("says so when the fields of the panel have put its prices the wrong way round: %o", (pair) => {
    state.draftPair.value = pair;

    expect(view.keyOf("pair-upper", "Set both").obstacle).toBe("The upper price must be above the lower one.");
  });

  test("without a price of the market nothing can be said against it", () => {
    state.lastPrice.value = null;

    expect(view.keyOf("pair-upper", "Set both").obstacle).toBe("");
  });
});
