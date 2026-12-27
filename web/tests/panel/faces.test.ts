// @vitest-environment happy-dom
import { beforeEach, expect, test } from "vitest";
import { type Face, faceOf, isReasonMinor, reason } from "../../src/panel/faces.ts";
import { quantityProblem } from "../../src/panel/inputs.ts";
import type { Armed, Side, Trade } from "../../src/protocol.ts";
import { server } from "../../src/net/api.ts";
import { chosenQuantity, chosenRule, isReversing } from "../../src/settings.ts";
import { ask, bid, connection, draftPrice, lastPrice, market, pad, status, trade } from "../../src/state.ts";
import { EMPTY_TRADE, NASDAQ, PAD, positionOf, RULE, SIGNAL_BAR } from "../fake_page.ts";
import { leg, longTrade, openGroup, reversal, tradeOf, waitingGroup } from "../orders/build.ts";
import { openStage, type Stage } from "./stage.ts";

let stage: Stage;

beforeEach(() => {
  quantityProblem.value = "";
  stage = openStage(null);
});

const texts = (face: Face): readonly string[] => [face.name.value, face.price.value, face.risk.value];
const desk = (values: Partial<Trade>): void => stage.frame(() => (trade.value = { ...EMPTY_TRADE, ...values }));
const armed = (values: Partial<Armed> = {}): Armed => ({
  id: "a1",
  symbol: "MES",
  side: 1,
  quantity: 1,
  bar: 3300,
  rule: RULE,
  reverse: false,
  ...values,
});

test("flat: what the key does, its price and its risk for the chosen contracts", () => {
  expect(texts(faceOf("now", 1))).toEqual(["Buy stop", "6912.00", "$21.25"]);
  expect(texts(faceOf("close", -1))).toEqual(["Sell at close", "6907.75", "$21.25"]);

  stage.frame(() => (chosenQuantity.value = { paper: 3 }));

  expect(texts(faceOf("now", 1))).toEqual(["Buy stop", "6912.00", "$63.75"]);
});

test("a risk of a hundred dollars and more has no cents, they would not fit", () => {
  stage.frame(() => (chosenQuantity.value = { paper: 5 }));

  expect(faceOf("now", 1).risk.value).toBe("$106");
});

test("a stop entry that the market has passed gets in at once: the risk goes from the quote, the price stays that of the order", () => {
  stage.frame(() => ([bid.value, lastPrice.value, ask.value] = [27650, 27650, 27651]));
  expect(texts(faceOf("now", 1))).toEqual(["Buy stop", "6912.00", "$25.00"]);
  expect(faceOf("now", 1).preview.value).toMatchObject({ entry: 27651, stop: 27631, target: 27682 });

  stage.frame(() => ([bid.value, lastPrice.value, ask.value] = [27628, 27629, 27629]));
  expect(texts(faceOf("now", -1))).toEqual(["Sell stop", "6907.75", "$25.00"]);
  expect(faceOf("now", -1).preview.value).toMatchObject({ entry: 27628, stop: 27648, target: 27597 });
});

test("at market: the other side of the quote, and the risk from there to the stop of the rule", () => {
  expect(texts(faceOf("market", 1))).toEqual(["Buy", "6910.25", "$12.50"]);
  expect(texts(faceOf("market", -1))).toEqual(["Sell", "6910.00", "$10.00"]);
});

test("in the direction of the position more is added, and the risk goes to the stop that is there", () => {
  stage.frame(() => (trade.value = longTrade()));

  expect(texts(faceOf("now", 1))).toEqual(["Add at stop", "6912.00", "$42.50"]);
  expect(faceOf("now", 1).preview.value).toMatchObject({ side: 1, entry: 27648, stop: 27614, target: 27671 });
});

test("against the position the key ends it and risks nothing, or it turns it around", () => {
  stage.frame(() => (trade.value = longTrade()));
  expect(texts(faceOf("now", -1))).toEqual(["Exit at stop", "6907.75", ""]);
  expect(texts(faceOf("market", -1))).toEqual(["Exit", "6910.00", ""]);
  expect(faceOf("now", -1).preview.value).toMatchObject({ side: -1, entry: 27631, stop: null, target: null, isReversing: false });

  stage.frame(() => (isReversing.value = true));

  expect(texts(faceOf("now", -1))).toEqual(["Reverse at stop", "6907.75", "$21.25"]);
  expect(faceOf("now", -1).preview.value).toMatchObject({ side: -1, entry: 27631, stop: 27648, target: 27597, isReversing: true });
});

test("an order at a price: above the market a buy waits as a stop, below it as a limit", () => {
  const [buy, sell] = [faceOf("price", 1), faceOf("price", -1)];
  stage.frame(() => (draftPrice.value = 27650));
  expect([buy.name.value, sell.name.value]).toEqual(["Buy stop", "Sell limit"]);
  expect([buy.way.value, sell.way.value]).toEqual(["stop", "limit"]);

  stage.frame(() => {
    lastPrice.value = 27655;
    ask.value = 27655;
  });
  expect([buy.name.value, sell.name.value]).toEqual(["Buy limit", "Sell stop"]);
  expect(buy.preview.value).toMatchObject({ side: 1, entry: 27650, stop: 27631, target: 27688 });
});

test("without a market an order at a price is called as if the price were better than the market", () => {
  stage.frame(() => {
    draftPrice.value = 27650;
    lastPrice.value = null;
  });

  expect([faceOf("price", 1).name.value, faceOf("price", -1).name.value]).toEqual(["Buy limit", "Sell stop"]);
});

test("the preview needs a key that is on", () => {
  expect(faceOf("now", 1).preview.value).not.toBeNull();

  stage.frame(() => (connection.value = "lost"));

  expect(faceOf("now", 1).preview.value).toBeNull();
});

test("without a symbol the keys have a name and no price", () => {
  stage.frame(() => (market.value = null));

  expect(texts(faceOf("now", 1))).toEqual(["Buy stop", "–", ""]);
});

// --- armed ---

test("an armed entry shows the price that would be used now, and that a press takes it back", () => {
  desk({ armed: [armed()] });

  expect(texts(faceOf("close", 1))).toEqual(["Armed to buy", "6912.00", "Cancel"]);
  expect(faceOf("close", 1).armed.value.map(({ id }) => id)).toEqual(["a1"]);
  expect(texts(faceOf("close", -1))).toEqual(["Sell at close", "6907.75", "$21.25"]);
  expect(texts(faceOf("now", 1))).toEqual(["Buy stop", "6912.00", "$21.25"]);
});

test("of several armed entries of a side the newest is shown and all of them are taken back", () => {
  desk({ armed: [armed(), armed({ id: "a2", quantity: 2 }), armed({ id: "other", symbol: "NQ" })] });

  expect(faceOf("close", 1).name.value).toBe("Armed to buy 2");
  expect(faceOf("close", 1).armed.value.map(({ id }) => id)).toEqual(["a1", "a2"]);
});

test("the price is that of the newest one: the older one still belongs to the bar that has just ended", () => {
  stage.frame(() => {
    trade.value = { ...EMPTY_TRADE, armed: [armed({ bar: 3000 }), armed({ id: "a2", bar: 3300 })] };
    pad.value = { ...PAD, close: { ...SIGNAL_BAR, time: 3300, buy: [27652, 27640, 27676] } };
  });

  expect(faceOf("close", 1).price.value).toBe("6913.00");
});

test("an armed entry whose bar has no trade yet has no price, and can be taken back", () => {
  stage.frame(() => {
    trade.value = { ...EMPTY_TRADE, armed: [armed()] };
    pad.value = { ...PAD, close: null };
  });

  expect(texts(faceOf("close", 1))).toEqual(["Armed to buy", "–", "Cancel"]);
  expect(faceOf("close", 1).obstacle.value).toBe("");
});

test("while the bar has ended and the next one has no trade yet, the armed entry shows the price of the bar it waits for", () => {
  stage.frame(() => {
    trade.value = { ...EMPTY_TRADE, armed: [armed({ bar: 3000 })] };
    pad.value = { ...PAD, close: null };
  });

  expect(texts(faceOf("close", 1))).toEqual(["Armed to buy", "6912.00", "Cancel"]);
  expect(faceOf("close", 1).obstacle.value).toBe("");
});

/** What the chart shows while the pointer is on the key: side, entry, stop, target. */
const lines = (of: Side): readonly unknown[] => {
  const { side, entry, stop, target } = faceOf("close", of).preview.value ?? {};
  return [side, entry, stop, target];
};

test("an armed entry keeps the rule it was armed with, whatever the ticket says now", () => {
  desk({ armed: [armed()] });
  expect(lines(1)).toEqual([1, 27648, 27631, 27682]);

  // The prices of the pad follow the ticket.
  stage.frame(() => {
    chosenRule.value = { mode: "swing", ticks: {}, r: 0 };
    pad.value = { ...PAD, close: { ...SIGNAL_BAR, time: 3300, buy: [27648, 27631, null] } };
  });
  expect(lines(1)).toEqual([1, 27648, 27631, 27682]);

  // Where the stop of another rule is, only the desk knows.
  stage.frame(() => (chosenRule.value = { mode: "bar", ticks: {}, r: 2 }));
  expect(lines(1)).toEqual([1, 27648, null, null]);
});

test("an armed entry against the position ends it, unless it was armed to turn it around", () => {
  const short = { positions: [positionOf(-2)] };
  desk({ ...short, armed: [armed()] });
  stage.frame(() => (isReversing.value = true));
  expect(lines(1)).toEqual([1, 27648, null, null]);

  desk({ ...short, armed: [armed({ reverse: true })] });
  stage.frame(() => (isReversing.value = false));
  expect(lines(1)).toEqual([1, 27648, 27631, 27682]);
});

test("the chart tells of an armed entry what it was armed with, whatever the ticket says now", () => {
  desk({ positions: [positionOf(-2)], armed: [armed({ quantity: 2, reverse: true })] });
  expect(faceOf("close", 1).preview.value).toMatchObject({ quantity: 2, isReversing: true });

  desk({ positions: [positionOf(-2)], armed: [armed({ quantity: 2 })] });
  stage.frame(() => {
    chosenQuantity.value = { paper: 3 };
    isReversing.value = true;
  });

  expect(faceOf("close", 1).preview.value).toMatchObject({ quantity: 2, isReversing: false });
  expect(faceOf("now", 1).preview.value).toMatchObject({ quantity: 3, isReversing: true });
});

test("an armed entry in the direction of the position gets the exits that are there", () => {
  desk({ ...longTrade(), armed: [armed()] });

  expect(lines(1)).toEqual([1, 27648, 27614, 27671]);
});

test("an armed entry can be taken back as long as the page is connected, whatever keeps new ones away", () => {
  desk({ armed: [armed()], link: "down" });
  expect(faceOf("close", 1).obstacle.value).toBe("");
  expect(faceOf("close", -1).obstacle.value).toBe("Orders are not connected.");

  stage.frame(() => (connection.value = "lost"));

  expect(faceOf("close", 1).obstacle.value).toBe("Not connected to the server.");
});

// --- why a key is off ---

const isOpen = { isOpen: true, until: 0, isStale: false };

test.each([
  ["Not connected to the server.", () => (connection.value = "lost")],
  ["Orders are not connected.", () => (trade.value = null)],
  ["Orders are not connected.", () => (trade.value = { ...EMPTY_TRADE, link: "degraded" })],
  ["The market is closed.", () => (status.value = { t: "status", feed: "ready", reason: "", markets: { MES: { ...isOpen, isOpen: false } } })],
  ["There are no new prices.", () => (status.value = { t: "status", feed: "ready", reason: "", markets: { MES: { ...isOpen, isStale: true } } })],
  ["There are no live prices.", () => (status.value = { t: "status", feed: "down", reason: "no gateway on port 4001", markets: { MES: isOpen } })],
  ["There is no finished bar yet.", () => (pad.value = null)],
  ["Contracts: a number from 1 to 5.", () => (quantityProblem.value = "Contracts: a number from 1 to 5.")],
])("%s keeps every entry off, and the panel says so", (why, change) => {
  expect(reason.value).toBe("");

  stage.frame(change);

  expect(reason.value).toBe(why);
  for (const face of [faceOf("now", 1), faceOf("close", -1), faceOf("market", 1)]) expect(face.obstacle.value).toBe(why);
});

test("a limit of the day and a wrong number of contracts never keep the trader from leaving", () => {
  stage.frame(() => {
    trade.value = longTrade({ day: { ...EMPTY_TRADE.day, blocked: "the loss of today is $302.18, no more entries" } });
    quantityProblem.value = "Contracts: a number from 1 to 5.";
  });

  expect(faceOf("now", -1).obstacle.value).toBe("");
  expect(faceOf("market", -1).obstacle.value).toBe("");
  expect(faceOf("now", 1).obstacle.value).toBe("The loss of today is $302.18, no more entries");
  expect(reason.value).toBe("No more entries today.");
});

test("without live prices a position can still be left", () => {
  stage.frame(() => {
    trade.value = longTrade();
    status.value = { t: "status", feed: "degraded", reason: "", markets: { MES: isOpen } };
  });

  expect([faceOf("now", -1), faceOf("market", -1)].map((face) => face.obstacle.value)).toEqual(["", ""]);
  expect(faceOf("market", 1).obstacle.value).toBe("There are no live prices.");
});

test("the way out at the market needs no finished bar", () => {
  stage.frame(() => {
    trade.value = longTrade();
    pad.value = null;
  });

  expect(faceOf("market", -1).obstacle.value).toBe("");
  expect(faceOf("market", 1).obstacle.value).toBe("There is no finished bar yet.");
  expect(faceOf("now", -1).obstacle.value).toBe("There is no finished bar yet.");
});

test("right before the break the desk takes nothing new, unless the trader keeps his positions; the way out stays open", () => {
  const now = Math.floor(server().nowMs() / 1000);
  const closes = (at: number, isKept: boolean): void => stage.frame(() => (trade.value = longTrade({ flatten: { at, isKept } })));
  closes(now + 1, false);
  expect(reason.value).toBe("");

  closes(now, false);
  expect(reason.value).toBe("No new trades right before the break.");
  expect(faceOf("now", 1).obstacle.value).toBe("No new trades right before the break.");
  expect(faceOf("now", -1).obstacle.value).toBe("");

  closes(now, true);
  expect(reason.value).toBe("");
});

test("while the position is being closed nothing is added to it and nothing ends it twice", () => {
  stage.frame(() => (trade.value = tradeOf([{ ...openGroup(), isClosing: true }], { positions: [positionOf(2)] })));

  expect(reason.value).toBe("The position is being closed.");
  expect(faceOf("now", 1).obstacle.value).toBe("The position is being closed.");
  expect(faceOf("market", -1).obstacle.value).toBe("The position is being closed.");
});

test("while a part of the position is being closed nothing is added to it, but the rest can be left", () => {
  stage.frame(() => (trade.value = longTrade({ groups: [{ ...openGroup(), isShrinking: true }] })));

  expect(reason.value).toBe("A part of the position is being closed.");
  expect(faceOf("now", 1).obstacle.value).toBe("A part of the position is being closed.");
  expect([faceOf("now", -1), faceOf("market", -1)].map((face) => face.obstacle.value)).toEqual(["", ""]);
});

test("before the first trade of a bar only the keys of that bar wait", () => {
  stage.frame(() => (pad.value = { ...PAD, close: null }));

  expect(faceOf("close", 1).obstacle.value).toBe("The next bar has no trade yet.");
  expect(faceOf("now", 1).obstacle.value).toBe("");
  expect(reason.value).toBe("The next bar has no trade yet.");
});

// The sample bar: a buy stop at 27648, a sell stop at 27631, and the desk follows the market for 4 ticks.
test("the desk does not run after a market that has left the stop behind, and the key says so until the price comes back", () => {
  const goes = (price: number): void => stage.frame(() => (lastPrice.value = price));
  goes(27652);
  expect([faceOf("now", 1).obstacle.value, reason.value]).toEqual(["", ""]);

  goes(27653);
  expect(faceOf("now", 1).obstacle.value).toBe("The market is already 1.25 above 6912.00.");
  expect(faceOf("now", 1).preview.value).toBeNull();
  expect(reason.value).toBe("The market is already 1.25 above 6912.00.");
  expect(faceOf("now", -1).obstacle.value).toBe("");

  goes(27626);
  expect(faceOf("now", 1).obstacle.value).toBe("");
  expect(reason.value).toBe("The market is already 1.25 below 6907.75.");
  expect(faceOf("close", -1).obstacle.value).toBe("");
});

test("how far the desk follows the market comes from the server", () => {
  desk({ limits: { ...EMPTY_TRADE.limits, symbols: { MES: { maxChaseTicks: 0, rule: RULE } } } });
  stage.frame(() => (lastPrice.value = 27649));

  expect(faceOf("now", 1).obstacle.value).toBe("The market is already 0.25 above 6912.00.");
});

test("in the Nasdaq the desk follows the market further, as it moves faster", () => {
  const goes = (price: number): void => stage.frame(() => (lastPrice.value = price));
  stage.frame(() => (market.value = NASDAQ));
  goes(27664);
  expect(faceOf("now", 1).obstacle.value).toBe("");

  goes(27665);
  expect(faceOf("now", 1).obstacle.value).toBe("The market is already 4.25 above 6912.00.");
});

// Engine and page know the same rule: test_a_stop_entry_needs_half_of_the_way_to_its_target in tests/orders/test_flow_entries.py.
test("after a small bar a key is off as soon as more than half of the way to its target is gone", () => {
  const goes = (price: number): void => stage.frame(() => (lastPrice.value = price));
  stage.frame(() => (market.value = NASDAQ));
  stage.frame(() => (pad.value = { ...PAD, now: { ...SIGNAL_BAR, buy: [27648, 27636, 27660] } }));
  goes(27654);
  expect(faceOf("now", 1).obstacle.value).toBe("");

  goes(27655);
  expect(faceOf("now", 1).obstacle.value).toBe("Half of the way to the target 6915.00 is gone.");
  expect(faceOf("now", 1).preview.value).toBeNull();
});

test("a stop that ends the position is too late as soon as the market is there, also when it opens the opposite one", () => {
  desk(longTrade());
  stage.frame(() => (lastPrice.value = 27632));
  expect(faceOf("now", -1).obstacle.value).toBe("");

  stage.frame(() => (lastPrice.value = 27631));
  expect(faceOf("now", -1).obstacle.value).toBe("The market is already at 6907.75.");
  expect(reason.value).toBe("The market is already at 6907.75.");

  stage.frame(() => {
    isReversing.value = true;
    lastPrice.value = 27630;
  });
  expect(faceOf("now", -1).obstacle.value).toBe("The market is already below 6907.75.");
});

/** The last bar moves its two prices there. The long trade of the samples has its stop at 27614 and its target at 27671. */
const lastBar = (buyAt: number, sellAt: number): void =>
  stage.frame(() => (pad.value = { ...PAD, now: { ...SIGNAL_BAR, buy: [buyAt, sellAt, null], sell: [sellAt, buyAt, null] }, close: null }));

test("nothing is added where an exit of the position comes first, the desk refuses it", () => {
  desk(longTrade());
  lastBar(27670, 27631);
  expect(faceOf("now", 1).obstacle.value).toBe("");

  lastBar(27671, 27631);
  expect(faceOf("now", 1).obstacle.value).toBe("The target at 6917.75 comes first.");

  stage.frame(() => (draftPrice.value = 27614));
  expect(faceOf("price", 1).name.value).toBe("Add at limit");
  expect(faceOf("price", 1).obstacle.value).toBe("The stop at 6903.50 comes first.");
});

test("the stop is not sent where it is already, nor further away; one trade without a stop is reason enough to send it", () => {
  desk(longTrade());
  lastBar(27648, 27615);
  expect(faceOf("now", -1).obstacle.value).toBe("");

  for (const price of [27614, 27613]) {
    lastBar(27648, price);
    expect(faceOf("now", -1).obstacle.value).toBe("The stop is already at 6903.50.");
  }

  desk(tradeOf([openGroup(), { ...openGroup("bare", 21), legs: [leg(21, "stop", 27614, { status: "cancelling" })] }], { positions: [positionOf(4)] }));
  expect(faceOf("now", -1).obstacle.value).toBe("");
});

test("a position is not turned around where a nearer stop would have ended it before", () => {
  stage.frame(() => (isReversing.value = true));
  desk(longTrade());
  lastBar(27648, 27614);
  expect(faceOf("now", -1).obstacle.value).toBe("");

  lastBar(27648, 27613);

  expect(faceOf("now", -1).obstacle.value).toBe("The stop at 6903.50 comes first.");
});

test("a position is turned around by one entry, which waits where its last stop is", () => {
  stage.frame(() => (isReversing.value = true));
  const obstacles = (): readonly string[] => (["now", "close", "market"] as const).map((kind) => faceOf(kind, -1).obstacle.value);
  desk(longTrade({ groups: [openGroup(), reversal(27613)] })); // it waits since before the position, for itself
  expect(obstacles()).toEqual(["", "", ""]);

  desk(longTrade({ groups: [openGroup(), reversal(27614)] }));

  const why = "A reversal is already waiting.";
  expect(obstacles()).toEqual([why, why, why]);
  expect([reason.value, isReasonMinor.value]).toEqual([why, true]);
  expect(faceOf("now", 1).obstacle.value).toBe("");
  stage.frame(() => (isReversing.value = false));
  expect(faceOf("now", -1).obstacle.value).toBe("");
});

test("why the key that leaves is off is told before why the one that adds is", () => {
  desk(longTrade());

  lastBar(27671, 27614);
  expect(reason.value).toBe("The stop is already at 6903.50.");

  lastBar(27671, 27615);
  expect(reason.value).toBe("The target at 6917.75 comes first.");
});

test("what keeps every entry of a side off is told before what keeps one key off", () => {
  desk(longTrade());
  stage.frame(() => (lastPrice.value = 27630));
  expect(reason.value).toBe("The market is already below 6907.75.");

  stage.frame(() => (chosenQuantity.value = { paper: 4 }));

  expect(reason.value).toBe("That would be 6 contracts, the limit is 5.");
});

test("what keeps all new trades away is told before what keeps one key off", () => {
  desk(longTrade());
  lastBar(27671, 27614);
  expect([reason.value, isReasonMinor.value]).toEqual(["The stop is already at 6903.50.", true]);

  stage.frame(() => (quantityProblem.value = "Contracts: a number from 1 to 5."));

  expect([reason.value, isReasonMinor.value]).toEqual(["Contracts: a number from 1 to 5.", false]);
});

test("the foot of the panel tells of the limits of the day, so there is room for why one key is off; that comes and goes with the price", () => {
  desk(longTrade({ day: { ...EMPTY_TRADE.day, blocked: "2 losing trades today, no more entries" } }));
  expect([reason.value, isReasonMinor.value]).toEqual(["No more entries today.", false]);

  stage.frame(() => (lastPrice.value = 27630));

  expect([reason.value, isReasonMinor.value]).toEqual(["The market is already below 6907.75.", true]);
});

test("a limit far on the other side of the quote is a mistake too", () => {
  stage.frame(() => {
    draftPrice.value = 27650;
    lastPrice.value = 27651;
    ask.value = 27646;
  });
  expect(faceOf("price", 1).name.value).toBe("Buy limit");
  expect(faceOf("price", 1).obstacle.value).toBe("");

  stage.frame(() => (ask.value = 27645));
  expect(faceOf("price", 1).obstacle.value).toBe("The limit lies 1.25 beyond the market.");
});

test("more than the account may hold is not offered: open and ordered contracts of all symbols count, whatever contract they are in", () => {
  const partly = { ...waitingGroup("w", 21, 2), contractId: 10, legs: [leg(21, "entry", 27660, { quantity: 2, filled: 1 })] };
  const elsewhere = { ...openGroup("n", 31, 1), symbol: "MNQ" };
  const short = { ...waitingGroup("s", 41, 4), side: -1 } as const; // only the larger side of a symbol counts
  desk(tradeOf([openGroup(), partly, elsewhere, short], { positions: [positionOf(2)] }));
  expect(faceOf("now", 1).obstacle.value).toBe("");

  stage.frame(() => (chosenQuantity.value = { paper: 2 }));

  const why = "6 contracts in all symbols, the limit is 5.";
  for (const kind of ["now", "close", "market", "price"] as const) expect(faceOf(kind, 1).obstacle.value).toBe(why);
  expect(reason.value).toBe(why);
  expect(faceOf("market", -1).obstacle.value).toBe("");

  stage.frame(() => (trade.value = null)); // then nobody knows the limit
  expect(faceOf("price", 1).objection.value).toBe("Choose a price first.");
});

test("without a quote there is no order at market, without a price none at a price", () => {
  stage.frame(() => (ask.value = null));
  expect([faceOf("market", 1).obstacle.value, reason.value]).toEqual(["There is no quote right now.", "There is no quote right now."]);
  expect(faceOf("market", -1).obstacle.value).toBe("");
  expect(faceOf("price", 1).obstacle.value).toBe("Choose a price first.");

  stage.frame(() => (draftPrice.value = 27600));
  expect(faceOf("price", 1).obstacle.value).toBe("");
});

test("as long as no price is chosen, nothing is said about one", () => {
  desk(longTrade());
  expect(faceOf("price", -1).obstacle.value).toBe("Choose a price first.");

  desk(tradeOf([openGroup()], { positions: [positionOf(-2)] }));

  expect(faceOf("price", 1).obstacle.value).toBe("Choose a price first.");
});

test("a limit against the position is what the target is for", () => {
  stage.frame(() => {
    trade.value = longTrade();
    draftPrice.value = 27660;
  });

  expect(faceOf("price", -1).name.value).toBe("Set target");
  expect(faceOf("price", -1).obstacle.value).toBe("To take profit there, move the target.");
  expect(faceOf("price", 1).obstacle.value).toBe("");
});

test("the rule of the ticket counts for the preview at once", () => {
  stage.frame(() => (chosenRule.value = { mode: "ticks", ticks: { ES: 8 }, r: 3 }));

  expect(faceOf("market", 1).preview.value).toMatchObject({ side: 1, entry: 27641, stop: 27640 - 8, target: 27640 + 24 });
});
