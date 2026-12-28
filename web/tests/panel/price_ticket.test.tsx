// @vitest-environment happy-dom
import { batch } from "@preact/signals";
import { beforeEach, expect, test } from "vitest";
import { live } from "../../src/data/live.ts";
import { PriceTicket } from "../../src/panel/price_ticket.tsx";
import { chosenQuantity, hours, isPriceTicketOpen } from "../../src/settings.ts";
import { draftPair, draftPrice, lastPrice, market, trade } from "../../src/state.ts";
import { CONTRACT, EMPTY_TRADE, NASDAQ, RULE } from "../fake_page.ts";
import { closes } from "../data/build.ts";
import { leg, longTrade, openGroup, tradeOf, waitingGroup } from "../orders/build.ts";
import { click, openStage, type Stage, strike, typeInto } from "./stage.ts";

/** The bars of the last hour go from 27632 to 27647. */
const HOUR = { upper: 27648, lower: 27631 };

beforeEach(() => {
  hours.value = "all";
});

function open(prepare: () => void = () => {}): Stage {
  const stage = openStage(<PriceTicket />, () => {
    isPriceTicketOpen.value = true;
    prepare();
  });
  return stage;
}
const field = (stage: Stage, label: string): HTMLInputElement => stage.get<HTMLInputElement>(`input[aria-label="${label}"]`);
const hints = (stage: Stage): readonly (string | null)[] => stage.all(".ticket-hint").map((hint) => hint.textContent);
const fold = (stage: Stage): HTMLButtonElement => stage.key("Order at a price");

// --- folding ---

test("folded there is one key and nothing on the chart; it opens with the last price and the range of the last hour", () => {
  const stage = openStage(<PriceTicket />);
  expect(stage.all("button")).toHaveLength(1);
  expect(fold(stage).getAttribute("aria-expanded")).toBe("false");
  expect([draftPrice.value, draftPair.value]).toEqual([null, null]);

  stage.frame(() => fold(stage).click());

  expect(fold(stage).getAttribute("aria-expanded")).toBe("true");
  expect([draftPrice.value, draftPair.value]).toEqual([27640, HOUR]);
  expect(field(stage, "Price of the order").value).toBe("6910.00");
  expect(field(stage, "Upper price").value).toBe("6912.00");
  expect(field(stage, "Lower price").value).toBe("6907.75");
});

test("folding takes the lines off the chart", () => {
  const stage = open();

  stage.frame(() => fold(stage).click());

  expect([draftPrice.value, draftPair.value]).toEqual([null, null]);
});

test("a folded ticket puts nothing on the chart, whatever contract comes", () => {
  const stage = open();
  stage.frame(() => fold(stage).click());

  stage.frame(() => {
    if (market.value !== null) market.value = { ...market.value, contract: { ...CONTRACT, id: 12 } };
  });

  expect([draftPrice.value, draftPair.value]).toEqual([null, null]);
});

test("a price that was chosen on the chart is kept when the ticket opens", () => {
  open(() => (draftPrice.value = 27600));

  expect(draftPrice.value).toBe(27600);
});

test("a ticket that was left open waits for the first price", () => {
  const stage = open(() => (lastPrice.value = null));
  expect(draftPrice.value).toBeNull();

  stage.frame(() => (lastPrice.value = 27640));
  expect(draftPrice.value).toBe(27640);

  stage.frame(() => (lastPrice.value = 27650));
  expect(draftPrice.value).toBe(27640);
});

test("another contract gets prices of its own; the same one after a reconnect keeps what the trader has cleared", () => {
  const stage = open();
  stage.frame(() => (draftPrice.value = null));
  stage.frame(() => {
    if (market.value !== null) market.value = { ...market.value };
  });
  expect(draftPrice.value).toBeNull();

  stage.frame(() =>
    batch(() => {
      if (market.value !== null) market.value = { ...market.value, contract: { ...CONTRACT, id: 12 } };
      lastPrice.value = 100_000;
    }),
  );

  expect(draftPrice.value).toBe(100_000);
});

// --- the price ---

test("the field and the line on the chart are the same price", () => {
  const stage = open();

  typeInto(field(stage, "Price of the order"), "6905,25");
  expect(draftPrice.value).toBe(27621);

  stage.frame(() => (draftPrice.value = 27630)); // dragged on the chart
  expect(field(stage, "Price of the order").value).toBe("6907.50");
});

test("the arrow keys move it by a tick, with shift by four", () => {
  const stage = open();
  const price = field(stage, "Price of the order");

  strike(price, "ArrowUp");
  expect(draftPrice.value).toBe(27641);
  strike(price, "ArrowDown", true);

  expect(draftPrice.value).toBe(27637);
});

test("the names follow from the price, the risk stands below them", () => {
  const stage = open();

  typeInto(field(stage, "Price of the order"), "6905");
  stage.frame();

  expect(stage.all(".order-key-name").map((name) => name.textContent)).toEqual(["Buy limit", "Sell stop"]);
  // 27620 is below the bar: twenty ticks for the buy, up to 27648 for the sell
  expect(hints(stage)[0]).toBe("Risk $25.00 to buy, $35.00 to sell");
});

test("with a position only the key that adds risks something; a limit against it says what to do instead", () => {
  const stage = open(() => (trade.value = longTrade()));
  typeInto(field(stage, "Price of the order"), "6909");
  stage.frame();
  expect(hints(stage)[0]).toBe("Risk $27.50");

  typeInto(field(stage, "Price of the order"), "6915");
  stage.frame();

  expect(stage.key("Set target").disabled).toBe(true);
  expect(hints(stage)[0]).toBe("To take profit there, move the target.");
});

test("a text that is no price of this contract sends nothing and says so", () => {
  const stage = open(() => (draftPrice.value = 27620));
  for (const text of ["", "6905.1", "690", "69050"]) {
    typeInto(field(stage, "Price of the order"), text);
    stage.frame();
    expect([text, hints(stage)[0], stage.key("Sell stop").disabled]).toEqual([
      text,
      "Price: a multiple of 0.25 near the market.",
      true,
    ]);
    typeInto(field(stage, "Price of the order"), "6905");
    stage.frame();
  }

  expect(draftPrice.value).toBe(27620);
  expect(stage.key("Sell stop").disabled).toBe(false);
});

test("on the way to a price nothing is wrong yet after the point", () => {
  const stage = open();

  typeInto(field(stage, "Price of the order"), "6905.");

  expect(draftPrice.value).toBe(27620);
  expect(field(stage, "Price of the order").getAttribute("aria-invalid")).toBe("false");
});

test("after an order the field is empty, and a click into it proposes the last price", async () => {
  const stage = open(() => (draftPrice.value = 27600));

  click(stage.key("Buy limit"));
  await stage.pass(0);
  stage.frame();
  expect(stage.server.commands).toMatchObject([{ c: "at", type: "LMT", price: 27600 }]);
  expect(field(stage, "Price of the order").value).toBe("");
  expect(stage.key("Buy limit").disabled).toBe(true);
  expect(hints(stage)[0]).toBe("Choose a price first.");

  stage.frame(() => field(stage, "Price of the order").focus());

  expect(draftPrice.value).toBe(27640);
});

// --- the breakout ---

test("both orders of a breakout go out with one press, and their lines make room for the orders", async () => {
  const stage = open();
  expect(hints(stage)[1]).toBe("Risk $21.25 on either side");

  click(stage.key("Set both"));
  await stage.pass(0);

  expect(stage.server.commands).toEqual([
    { c: "pair", symbol: "MES", contractId: CONTRACT.id, position: 0, quantity: 1, ...HOUR },
  ]);
  expect(draftPair.value).toBeNull();
});

test("a press on both orders right after another symbol has come was meant for the range of the one before", async () => {
  const stage = open();

  stage.frame(() => batch(() => ([draftPair.value, market.value] = [null, NASDAQ])));
  stage.frame(); // now with a range of its own
  expect(stage.key("Set both").disabled).toBe(false);
  click(stage.key("Set both"));
  expect(stage.server.commands).toEqual([]);

  await stage.pass(300);
  click(stage.key("Set both"));
  expect(stage.server.commands).toMatchObject([{ c: "pair", symbol: "NQ" }]);
});

test("a refused breakout stays", async () => {
  const stage = open();
  stage.server.answer = { ok: false, code: "not_ready", text: "No prices." };

  click(stage.key("Set both"));
  await stage.pass(0);

  expect(draftPair.value).toEqual(HOUR);
});

test("a chart without bars proposes nothing for the breakout, and without a market there is no risk to tell", () => {
  const stage = open(() => live.store.reset([], false));
  expect([draftPrice.value, draftPair.value]).toEqual([27640, null]);

  stage.frame(() => {
    draftPair.value = HOUR;
    market.value = null;
  });

  expect(hints(stage)).toEqual(["", ""]);
});

test("only the last hour of the chart counts", () => {
  open(() => {
    const flat = closes(0, Array.from({ length: 11 }, () => 27_640));
    live.store.reset([{ time: 0, open: 1, high: 30_000, low: 1, close: 1 }, { time: 300, open: 27640, high: 27660, low: 27630, close: 27640 }, ...flat.map((bar) => ({ ...bar, time: bar.time + 600 }))], false);
  });

  expect(draftPair.value).toEqual({ upper: 27661, lower: 27629 });
});

test("two prices in the wrong order are offered the other way round, and the double click does not send them", async () => {
  const stage = open();
  typeInto(field(stage, "Upper price"), "6900");
  stage.frame();
  expect(draftPair.value).toEqual({ upper: 27600, lower: 27631 });
  expect(hints(stage)[1]).toBe("The upper price is below the lower one.");
  await stage.pass(300);

  click(stage.key("Swap"));
  stage.frame();
  expect(draftPair.value).toEqual({ upper: 27631, lower: 27600 });
  await stage.pass(300);
  click(stage.get(".breakout-key"));

  expect(stage.server.commands).toEqual([]);
});

test("nonsense is not swapped", () => {
  const stage = open(() => (draftPair.value = { upper: 27600, lower: 27631 }));

  typeInto(field(stage, "Lower price"), "x");
  stage.frame();

  expect(stage.key("Swap").disabled).toBe(true);
});

test.each([
  ["The two prices must differ.", { upper: 27640, lower: 27640 }],
  ["The market has already left this range.", { upper: 27640, lower: 27630 }],
  ["The market has already left this range.", { upper: 27660, lower: 27640 }],
])("%s", (why, pair) => {
  const stage = open();

  stage.frame(() => (draftPair.value = pair));

  expect(stage.key("Set both").disabled).toBe(true);
  expect(hints(stage)[1]).toBe(why);
});

test("nonsense in one of the two fields keeps both orders back", () => {
  const stage = open();

  typeInto(field(stage, "Lower price"), "x");
  stage.frame();

  expect(stage.key("Set both").disabled).toBe(true);
  expect(hints(stage)[1]).toBe("Price: a multiple of 0.25 near the market.");
});

test("a breakout is not possible with a position, so its rows make room for the keys of that", () => {
  const stage = open(() => (trade.value = longTrade()));
  const labels = (): readonly (string | null)[] => stage.all("input").map((input) => input.getAttribute("aria-label"));
  expect(draftPair.value).toBeNull();
  expect(labels()).toEqual(["Price of the order"]);
  expect(hints(stage)).toHaveLength(1);

  stage.frame(() => (trade.value = EMPTY_TRADE));

  expect(labels()).toEqual(["Price of the order", "Upper price", "Lower price"]);
});

test("while an entry waits there is no breakout, and no lines of one", () => {
  const stage = open(() => (trade.value = tradeOf([waitingGroup()])));

  expect(draftPair.value).toBeNull();
  expect(field(stage, "Upper price").disabled).toBe(true);
  expect(hints(stage)[1]).toBe("Only possible while no other entry waits.");
});

test.each([
  ["a trade", longTrade()],
  ["a waiting entry", tradeOf([waitingGroup()])],
])("after a symbol with %s the next one gets the lines of its breakout as well", (_, before) => {
  const stage = open(() => (trade.value = before));
  expect(draftPair.value).toBeNull();

  stage.frame(() => (market.value = NASDAQ));

  expect(draftPair.value).toEqual(HOUR);
});

test("an entry that waits for the close of its bar stands in the way of a breakout, in another symbol it does not", () => {
  const entry = { id: "a", side: 1, quantity: 1, bar: 3300, rule: RULE, reverse: false } as const;
  const stage = open(() => (trade.value = { ...EMPTY_TRADE, armed: [{ ...entry, symbol: "ES" }] }));
  expect(stage.key("Set both").disabled).toBe(false);

  stage.frame(() => (trade.value = { ...EMPTY_TRADE, armed: [{ ...entry, symbol: "MES" }] }));

  expect([stage.key("Set both").disabled, hints(stage)[1]]).toEqual([true, "Only possible while no other entry waits."]);
});

test("a breakout counts for the limit of contracts like every other entry", () => {
  const elsewhere = { ...openGroup("n", 31, 4), symbol: "NQ", contractId: NASDAQ.contract.id };
  const stage = open(() => (trade.value = tradeOf([elsewhere])));
  expect([stage.key("Set both").disabled, hints(stage)[1]]).toEqual([false, "Risk $21.25 on either side"]);

  stage.frame(() => (chosenQuantity.value = { paper: 2 }));

  expect([stage.key("Set both").disabled, hints(stage)[1]]).toEqual([true, "6 contracts in all symbols, the limit is 5."]);
});

test.each([1, -1] as const)("a position that is left in an older contract counts with the order on its side: %s", (side) => {
  const older = { ...openGroup("o", 31, 5), side, contractId: 7 };

  const stage = open(() => (trade.value = tradeOf([older])));

  expect([stage.key("Set both").disabled, hints(stage)[1]]).toEqual([true, "That would be 6 contracts, the limit is 5."]);
});

test("while two trades are open against each other there is no breakout, although they add up to no position", () => {
  const stage = open(() => (trade.value = tradeOf([openGroup(), { ...openGroup("s", 21), side: -1 }])));

  expect([stage.key("Set both").disabled, hints(stage)[1]]).toEqual([true, "Two opposite trades are open. Close them first."]);
});

test("a trade takes the lines of the breakout away; afterwards a click into a field proposes new ones", () => {
  const stage = open();
  expect(draftPair.value).toEqual(HOUR);

  stage.frame(() => (trade.value = longTrade()));
  expect(draftPair.value).toBeNull();

  stage.frame(() => (trade.value = EMPTY_TRADE));
  expect(draftPair.value).toBeNull();
  expect(hints(stage)[1]).toBe("Choose two prices first.");
  expect(stage.key("Set both").disabled).toBe(true);

  stage.frame(() => field(stage, "Lower price").focus());
  expect(draftPair.value).toEqual(HOUR);
});

test("a price typed into an empty breakout has the end of the range as its partner", () => {
  const stage = open();
  stage.frame(() => (draftPair.value = null));

  typeInto(field(stage, "Upper price"), "6913");

  expect(draftPair.value).toEqual({ upper: 27652, lower: 27631 });
});

test("what cannot be sent at all is said once, above the ticket, and the key is off", () => {
  const stage = open(() => (trade.value = { ...EMPTY_TRADE, link: "down" }));

  expect(stage.key("Set both").disabled).toBe(true);
  expect(stage.key("Set both").title).toBe("Orders are not connected.");
  expect(hints(stage)[1]).toBe("Risk $21.25 on either side");
});

test("an exit order that is left of a closed group is no waiting entry", () => {
  const stage = open(() => {
    trade.value = tradeOf([{ ...waitingGroup(), legs: [leg(5, "stop", 27631)] }], { positions: [] });
  });

  expect(hints(stage)[1]).toBe("Risk $21.25 on either side");
});
