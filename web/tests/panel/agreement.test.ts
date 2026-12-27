// @vitest-environment happy-dom
/**
 * The page says why an order is not possible, the desk has the last word: both must know the same rules. The table is
 * what the desk takes in some situations (tests/order_cases.py writes it).
 */

import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, test } from "vitest";
import { cancelObstacle, objectionTo } from "../../src/orders/objection.ts";
import { buyOffer, sellOffer } from "../../src/orders/offers.ts";
import { bracketsOf } from "../../src/orders/worth.ts";
import { faceOf } from "../../src/panel/faces.ts";
import { positionObstacle } from "../../src/panel/obstacles.ts";
import { breakEvenObstacle, halfObstacle } from "../../src/panel/open_position.ts";
import type { Side, Trade } from "../../src/protocol.ts";
import { chosenQuantity, isReversing } from "../../src/settings.ts";
import { ask, bid, draftPrice, lastPrice, market, trade } from "../../src/state.ts";
import { closingObjection, tradesOf } from "../../src/trade/closing.ts";
import { type OrderLine, orderLines } from "../../src/trade/lines.ts";
import { CONTRACT, MES } from "../fake_page.ts";
import { openStage, type Stage } from "./stage.ts";

/** The first and the last price of every stretch at which an order is taken. */
type Stretches = readonly (readonly [number, number])[];

interface Situation {
  readonly name: string;
  readonly contractId: number;
  readonly last: number;
  readonly trade: Trade;
  readonly entries: readonly {
    side: Side;
    quantity: number;
    reverse: boolean;
    market: boolean;
    /** Stop and target of an added trade. */
    exits: readonly [number, number | null] | null;
    prices: Stretches;
  }[];
  readonly orders: readonly { id: number; prices: Stretches; cancel: boolean }[];
  readonly position: { readonly close: boolean; readonly half: boolean; readonly breakEven: boolean } | null;
}

const FILE = resolve(import.meta.dirname, "../../../tests/order_cases.json");
const { reach, situations } = JSON.parse(readFileSync(FILE, "utf8")) as { reach: number; situations: readonly Situation[] };

/** The page in this situation. */
const openIn = (situation: Situation): Stage =>
  openStage(null, () => {
    market.value = { symbol: "MES", instrument: MES, contract: { ...CONTRACT, id: situation.contractId }, roll: null };
    trade.value = situation.trade;
    const { last } = situation;
    [lastPrice.value, bid.value, ask.value] = [last, last, last + 1];
  });

describe.each(situations)("$name", (situation) => {
  const prices = Array.from({ length: 2 * reach + 1 }, (_, index) => situation.last - reach + index);
  const taken = (stretches: Stretches): readonly number[] =>
    prices.filter((price) => stretches.some(([first, last]) => first <= price && price <= last));
  const lineOf = (id: number): OrderLine => {
    const line = orderLines(situation.trade.groups, situation.contractId).find(({ orderIds }) => orderIds.includes(id));
    if (line === undefined) throw new Error(`order ${id} is on no line`);
    return line;
  };

  test.each(situation.entries)("an entry: side $side, $quantity contracts, reverse $reverse", ({ side, quantity, reverse, ...desk }) => {
    const stage = openIn(situation);
    stage.frame(() => {
      chosenQuantity.value = { paper: quantity };
      isReversing.value = reverse;
    });
    const offer = side === 1 ? buyOffer : sellOffer;
    const isOffered = (price: number): boolean => {
      draftPrice.value = price;
      return offer.value.obstacle === "";
    };

    expect(prices.filter(isOffered)).toEqual(taken(desk.prices));
    const market = faceOf("market", side);
    expect(market.obstacle.value === "").toBe(desk.market);
    if (desk.exits !== null) expect([market.preview.value?.stop, market.preview.value?.target]).toEqual(desk.exits);
  });

  test("an order goes nowhere the desk would refuse, and is only kept from being filled at once", () => {
    const quote = { last: situation.last, bid: situation.last, ask: situation.last + 1 };
    for (const { id, ...desk } of situation.orders) {
      const line = lineOf(id);
      const { groups } = situation.trade;
      const closing = closingObjection(tradesOf(line, groups));
      const objection = (price: number): string => closing || objectionTo(line, price, quote, bracketsOf(line, groups));
      const refused = prices.filter((price) => !taken(desk.prices).includes(price));
      const kept = taken(desk.prices).map(objection).filter((why) => why !== "");

      expect(refused.filter((price) => objection(price) === "")).toEqual([]);
      expect(kept.filter((why) => !/To get (in|out) now, use (Fill now|Close)\.$/.test(why))).toEqual([]);
    }
  });

  test("what can be cancelled; the target of an entry that waits stays, because the broker ends the exits together", () => {
    for (const { id, cancel } of situation.orders) {
      const line = lineOf(id);
      const isKept = line.role === "target" && line.isWaiting;
      expect((closingObjection(tradesOf(line, situation.trade.groups)) || cancelObstacle(line)) === "").toBe(cancel && !isKept);
    }
  });
});

test.each(situations.filter(({ position }) => position !== null))("the keys of the position: $name", (situation) => {
  openIn(situation);
  const keys = { close: positionObstacle.value === "", half: halfObstacle.value === "", breakEven: breakEvenObstacle.value === "" };

  expect(keys).toEqual(situation.position);
});
