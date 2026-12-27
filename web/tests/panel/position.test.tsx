// @vitest-environment happy-dom
import { expect, test } from "vitest";
import { followPointer } from "../../src/panel/pointing.ts";
import { PositionCard } from "../../src/panel/position.tsx";
import type { Alert, Command, Trade } from "../../src/protocol.ts";
import { chosenQuantity, isReversing } from "../../src/settings.ts";
import { connection, lastPrice, market, preview, status, trade } from "../../src/state.ts";
import { CONTRACT, EMPTY_TRADE, MES, positionOf, RULE } from "../fake_page.ts";
import { group, leg, longTrade, openGroup, reversal, tradeOf } from "../orders/build.ts";
import { click, openStage, pointAt, pressDown, pressEnter, release, type Stage } from "./stage.ts";

const open = (value: Trade, prepare: () => void = () => {}): Stage =>
  openStage(<PositionCard />, () => {
    trade.value = value;
    prepare();
  });
const isOff = (stage: Stage, name: string): boolean => stage.key(name).disabled;
const exits = (stage: Stage): readonly (string | null)[] => stage.all(".position-exits > span").map((item) => item.textContent);

/** Short 3 from 27633.6: two groups with stops at different prices. */
const shortTrade = (values: Partial<Trade> = {}): Trade =>
  tradeOf(
    [
      group("a", [leg(1, "stop", 27650, { side: 1, quantity: 2 }), leg(2, "target", 27600, { side: 1, quantity: 2 })], { side: -1, quantity: 2, open: 2 }),
      group("b", [leg(3, "stop", 27655, { side: 1 }), leg(4, "target", 27600, { side: 1 })], { side: -1 }),
    ],
    { positions: [positionOf(-3, 27633.6)], ...values },
  );

test("without a position there is no card, and it appears with the first fill", () => {
  const stage = open(EMPTY_TRADE);
  expect(stage.all(".position")).toHaveLength(0);

  stage.frame(() => (trade.value = longTrade()));

  expect(stage.text(".position-line > b")).toBe("Long 2 at 6908.25");
});

test("two trades against each other do not look like no position", () => {
  const short = group("b", [leg(3, "stop", 27655, { side: 1, quantity: 2 })], { side: -1, quantity: 2, open: 2 });
  const stage = open(tradeOf([openGroup(), short], { positions: [] }));

  expect(stage.text(".position-line > b")).toBe("Long 2, short 2");

  stage.frame(() => (trade.value = EMPTY_TRADE));

  expect(stage.all(".position")).toHaveLength(0);
});

test("the result is that of the exact price and follows it without building anything anew", () => {
  const stage = open(longTrade());
  const nodes = stage.all("*");
  expect(stage.text(".position-result")).toBe("+$17.50");
  expect(stage.get(".position-result").className).toBe("position-result gain");

  stage.frame(() => (lastPrice.value = 27630));

  expect(stage.text(".position-result")).toBe("−$7.50");
  expect(stage.get(".position-result").className).toBe("position-result loss");
  expect(stage.all("*")).toEqual(nodes);
});

test("a result of nothing is neither green nor red", () => {
  const stage = open(longTrade(), () => (lastPrice.value = 27633));

  expect(stage.text(".position-result")).toBe("$0.00");
  expect(stage.get(".position-result").className).toBe("position-result");
});

test("an average between two ticks and without a price", () => {
  const stage = open(shortTrade());
  expect(stage.text(".position-line > b")).toBe("Short 3 at 6908.40");
  expect(stage.text(".position-result")).toBe("−$24.00");

  stage.frame(() => (lastPrice.value = null));

  expect(stage.text(".position-result")).toBe("");
});

test("a result made of an old price says so", () => {
  const stage = open(longTrade());
  expect(stage.get(".position-result").dataset["old"]).toBe("false");

  stage.frame(() => (status.value = { t: "status", feed: "ready", reason: "", markets: { MES: { isOpen: true, until: 90_000, isStale: true } } }));

  expect(stage.get(".position-result").dataset["old"]).toBe("true");
});

test("the exits say what they would bring", () => {
  const stage = open(longTrade());
  expect(exits(stage)).toEqual(["stop 6903.50, −$47.50", "target 6917.75, +$95.00"]);

  stage.frame(() => (trade.value = shortTrade()));
  expect(exits(stage)).toEqual(["2 stops, −$67.75", "target 6900.00, +$126"]);
});

test("a position without a stop, or with one for a part of it, stands out", () => {
  const stage = open(tradeOf([group("a", [])], { positions: [positionOf(1)] }));
  const isMissing = (): string | undefined => stage.get(".position-exits > span").dataset["missing"];
  expect(exits(stage)).toEqual(["no stop", "no target"]);
  expect(isMissing()).toBe("true");

  stage.frame(() => (trade.value = longTrade()));
  expect(isMissing()).toBe("false");

  stage.frame(() => (trade.value = longTrade({ positions: [positionOf(3)] })));
  expect(exits(stage)[0]).toBe("stop for 2 of 3");
  expect(isMissing()).toBe("true");
});

test("a stop that is being cancelled protects nothing any more", () => {
  const going = group("a", [leg(1, "stop", 27614, { status: "cancelling" })]);

  expect(exits(open(tradeOf([going], { positions: [positionOf(1)] })))[0]).toBe("no stop");
});

// --- closing ---

test("Close is the main key, and the only one", () => {
  const main = open(longTrade()).all('[data-weight="main"]');

  expect(main.map((key) => key.textContent)).toEqual(["Close"]);
});

test("Close takes the position that was shown", async () => {
  const stage = open(longTrade());

  click(stage.key("Close"));
  await stage.pass(0);

  expect(stage.server.commands).toEqual([{ c: "close", symbol: "MES", position: 2, quantity: null }]);
});

test.each([
  [2, 1],
  [3, 1],
  [5, 2],
])("Close half of %i contracts closes %i", async (quantity, half) => {
  const stage = open(longTrade({ positions: [positionOf(quantity)] }));
  expect(stage.key("Close half").title).toBe(`Closes ${half} of ${quantity} contracts`);

  click(stage.key("Close half"));
  await stage.pass(0);

  expect(stage.server.commands).toEqual([{ c: "close", symbol: "MES", position: quantity, quantity: half }]);
});

test("one contract has no half, but the key keeps its place", () => {
  const stage = open(longTrade({ positions: [positionOf(1)] }));
  const places = stage.all(".position-keys > button").map((key) => key.textContent);

  expect(places).toEqual(["Close", "Close half", "Break even", "Reverse"]);
  expect(isOff(stage, "Close half")).toBe(true);
  expect(stage.key("Close half").title).toBe("There is only one contract.");
});

test("while the position is being closed nothing can be pressed, and the key says so", () => {
  const stage = open(longTrade({ groups: [{ ...openGroup(), isClosing: true }] }));

  expect(stage.key("Closing").disabled).toBe(true);
  for (const name of ["Close half", "Break even", "Reverse", "Trail bars"]) {
    expect([name, isOff(stage, name), stage.key(name).title]).toEqual([name, true, "The position is being closed."]);
  }
});

test.each([
  ["a trade", [{ ...openGroup(), isShrinking: true }]],
  ["the newer one of two trades", [openGroup("o", 11, 1), { ...openGroup("p", 21, 1), isClosing: true }]],
])("while half of the position is being closed, %s, the rest can still be closed, protected and turned round", (_, groups) => {
  const stage = open(longTrade({ groups }), () => (lastPrice.value = 27660));

  expect(["Close", "Break even", "Trail bars", "Reverse"].filter((name) => isOff(stage, name))).toEqual([]);
  expect([isOff(stage, "Close half"), stage.key("Close half").title]).toEqual([true, "A part of the position is being closed."]);
});

test("whatever takes risk away works also when no entry is possible", () => {
  const closed = { MES: { isOpen: false, until: 0, isStale: false } };
  const stage = open(longTrade({ day: { ...EMPTY_TRADE.day, blocked: "3 losing trades today, no more entries" } }), () => {
    if (status.value !== null) status.value = { ...status.value, markets: closed };
  });

  expect(["Close", "Close half", "Trail bars"].map((name) => isOff(stage, name))).toEqual([false, false, false]);
  expect(isOff(stage, "Reverse")).toBe(true);
  expect(stage.key("Reverse").title).toBe("The market is closed.");
});

test("without a connection nothing works", () => {
  const stage = open(longTrade());

  stage.frame(() => (connection.value = "lost"));

  for (const name of ["Close", "Close half", "Break even", "Reverse", "Trail bars"]) {
    expect([name, isOff(stage, name), stage.key(name).title]).toEqual([name, true, "Not connected to the server."]);
  }
});

// --- break even ---

test("Break even is on as soon as the market is beyond the price the stop would get", async () => {
  const stage = open(longTrade());
  expect(stage.key("Break even").title).toBe("The stop goes to 6908.50.");

  stage.frame(() => (lastPrice.value = 27634));
  expect(isOff(stage, "Break even")).toBe(true);
  expect(stage.key("Break even").title).toBe("The market is not beyond 6908.50 yet.");

  stage.frame(() => (lastPrice.value = 27635));
  click(stage.key("Break even"));
  await stage.pass(0);

  expect(stage.server.commands).toEqual([{ c: "breakEven", symbol: "MES" }]);
});

test("a stop that is there already, or better, or on its way there, needs no Break even", () => {
  const withStop = (price: number, asked: number | null = null): Trade => longTrade({ groups: [group("a", [leg(1, "stop", price, { asked })])] });
  const stage = open(withStop(27634));
  const why = (): string => stage.key("Break even").title;
  expect(why()).toBe("The stop is already at 6908.50 or better.");

  stage.frame(() => (trade.value = withStop(27614, 27636)));
  expect(why()).toBe("The stop is already at 6908.50 or better.");

  stage.frame(() => (trade.value = withStop(27633)));
  expect(isOff(stage, "Break even")).toBe(false);

  stage.frame(() => (trade.value = longTrade({ groups: [group("a", [])] })));
  expect(why()).toBe("There is no stop to move. Use Protect now.");
});

test("as long as one of several stops can be moved, Break even is on", () => {
  const groups = [group("a", [leg(1, "stop", 27636)]), group("b", [leg(2, "stop", 27614)])];

  expect(isOff(open(longTrade({ groups })), "Break even")).toBe(false);
});

test("Break even of a short goes below the average", () => {
  const stage = open(shortTrade(), () => (lastPrice.value = 27620));

  expect(stage.key("Break even").title).toBe("The stops go to 6908.00.");
});

// --- reverse, trailing, opposite entries ---

test("a close waits as long as nobody knows what became of an order of the trade", () => {
  const lost = group("o", [leg(11, "target", 27671), leg(12, "stop", 27614, { status: "unknown" })]);
  const stage = open(longTrade({ groups: [{ ...lost, isClosing: true }] }));

  expect(stage.key("Closing").title).toBe("The close waits for a lost order.");
  expect(stage.key("Reverse").title).toBe("The close waits for a lost order.");
});

test("Reverse is off while an entry waits to turn the position around", () => {
  const stage = open(longTrade({ groups: [openGroup(), reversal(27614)] }));

  expect(stage.key("Reverse").title).toBe("A reversal is already waiting.");
  expect(isOff(stage, "Close")).toBe(false);
});

test("Reverse is off when the other side would get more contracts than the account may hold", () => {
  const short = group("s", [leg(31, "entry", 27600, { side: -1, quantity: 3 })], { side: -1, open: 0, quantity: 3 });
  const stage = open(longTrade({ groups: [openGroup(), short] }), () => (chosenQuantity.value = { paper: 2 }));
  expect(isOff(stage, "Reverse")).toBe(false);

  stage.frame(() => (chosenQuantity.value = { paper: 3 }));

  expect(stage.key("Reverse").title).toBe("That would be 6 contracts, the limit is 5.");
});

test("Reverse closes and opens the other way with the numbers of the ticket, whatever the switch says", async () => {
  const stage = open(longTrade(), () => (chosenQuantity.value = { paper: 1 }));
  expect(stage.key("Reverse").title).toBe("Closes the position and sells 1 at the market");

  click(stage.key("Reverse"));
  await stage.pass(0);

  expect(stage.server.commands).toEqual([
    {
      c: "market",
      symbol: "MES",
      contractId: CONTRACT.id,
      position: 2,
      quantity: 1,
      side: -1,
      rule: RULE,
      reverse: true,
    },
  ]);
});

test("pointing at Reverse shows the trade it opens, although an opposite entry exits, and a press takes the lines away", () => {
  const stage = open(longTrade());
  const stop = followPointer();

  pointAt(stage.key("Reverse"));
  expect(preview.value).toEqual({ side: -1, entry: 27640, stop: 27648, target: 27624, quantity: 1, isReversing: true });

  click(stage.key("Reverse"));
  expect(preview.value).toBeNull();
  stop();
});

test("while Reverse is off it shows nothing", () => {
  const stage = open(longTrade({ groups: [openGroup(), reversal(27614)] }));
  const stop = followPointer();

  pointAt(stage.key("Reverse"));

  expect(preview.value).toBeNull();
  stop();
});

test("a position that has turned meanwhile is not turned again by an old press", async () => {
  const stage = open(longTrade());
  stage.frame(() => (trade.value = shortTrade()));

  click(stage.key("Reverse"));
  await stage.pass(0);

  expect(stage.server.commands).toEqual([]);
});

test("the way the stops follow is that of the open trades; when they differ no key is pressed", () => {
  const trailing = (...modes: readonly ("off" | "bar" | "swing")[]): Trade =>
    longTrade({ groups: [...modes.map((trail, index) => ({ ...openGroup(`${index}`, index * 10), trail })), { ...group("w", []), open: 0, trail: "swing" }] });
  const stage = open(trailing("bar", "bar"));
  const pressed = (): readonly (string | null)[] =>
    stage.all('[aria-label="Trailing"] > [aria-pressed="true"]').map((key) => key.textContent);
  expect(pressed()).toEqual(["Trail bars"]);

  stage.frame(() => (trade.value = trailing("bar", "off")));
  expect(pressed()).toEqual([]);

  stage.frame(() => (trade.value = trailing("off")));
  expect(pressed()).toEqual(["Stop stays"]);
});

test("another way of following is sent once; the one that counts already is not", async () => {
  const stage = open(longTrade());

  click(stage.key("Stop stays"));
  click(stage.key("Trail swings"));
  await stage.pass(0);

  expect(stage.server.commands).toEqual([{ c: "trail", symbol: "MES", mode: "swing" }]);
});

test.each<[string, Command]>([
  ["Close", { c: "close", symbol: "MES", position: 2, quantity: null }],
  ["Break even", { c: "breakEven", symbol: "MES" }],
  ["Trail bars", { c: "trail", symbol: "MES", mode: "bar" }],
])("%s is meant for the position on the card, also when another symbol arrives during the press", async (name, command) => {
  const stage = open(longTrade());

  pressDown(stage.key(name));
  market.value = { symbol: "ES", instrument: { ...MES, symbol: "ES" }, contract: { ...CONTRACT, id: 31 }, roll: null };
  release(stage.key(name));
  await stage.pass(0);

  expect(stage.server.commands).toEqual([command]);
});

test("the switch for opposite entries", () => {
  const stage = open(longTrade());
  const isPressed = (name: string): string | null => stage.key(name).getAttribute("aria-pressed");
  expect([isPressed("Exits"), isPressed("Reverses")]).toEqual(["true", "false"]);

  stage.frame(() => stage.key("Reverses").click());
  expect(isReversing.value).toBe(true);
  expect([isPressed("Exits"), isPressed("Reverses")]).toEqual(["false", "true"]);

  stage.frame(() => pressEnter(stage.key("Exits")));
  expect(isReversing.value).toBe(false);
});

// --- the account ---

const differs: Alert = { kind: "mismatch", subject: "MES", level: "warn", text: "the account holds something else", orderIds: [], missing: null };
const holding = (atBroker: number, alerts: readonly Alert[] = [differs]): Trade => longTrade({ positions: [{ ...positionOf(2), atBroker }], alerts });

test("another position in the account is said in one line below the keys", () => {
  const stage = open(longTrade());
  expect(stage.all(".position-account")).toHaveLength(0);

  stage.frame(() => (trade.value = holding(3)));
  expect(stage.text(".position-account")).toBe("The account holds long 3 in this contract.");
  expect(stage.get(".position").lastElementChild).toBe(stage.get(".position-account"));

  stage.frame(() => (trade.value = holding(0)));
  expect(stage.text(".position-account")).toBe("The account holds nothing in this contract.");
});

test("with every fill the account and the desk differ for a moment: nothing appears and pushes the orders down", () => {
  const stage = open(longTrade());

  stage.frame(() => (trade.value = holding(0, [])));
  expect(stage.all(".position-account")).toHaveLength(0);

  stage.frame(() => (trade.value = holding(0, [{ ...differs, subject: "ES" }])));
  expect(stage.all(".position-account")).toHaveLength(0);
});
