/** Orders that do not exist yet: a price the trader is choosing, and the two prices of a breakout pair. */

import { moneyText, priceText } from "../format.ts";
import type { InstrumentInfo, Side } from "../protocol.ts";
import type { PairDraft } from "../state.ts";
import { type Intent, riskOf } from "../trade/intent.ts";
import { lineName } from "../trade/lines.ts";
import { type ChipKey, type Grip, type Row, type Stroke, WAITING } from "./rows.ts";

/** The key of the row with the single price. */
export const DRAFT_ROW = "draft";

type WaitingType = "STP" | "LMT";

/** What an order of one side means at the chosen price. */
export interface Offer {
  readonly type: WaitingType;
  readonly intent: Intent;
  /** Why it cannot be sent, as a sentence; empty when it can. */
  readonly obstacle: string;
}

interface DraftFacts {
  readonly grid: Pick<InstrumentInfo, "tickSize" | "decimals">;
  readonly quantity: number;
  /** A command of this draft is on its way. */
  readonly isBusy: boolean;
  readonly remove: () => void;
}

export interface PriceDraftFacts extends DraftFacts {
  readonly buy: Offer;
  readonly sell: Offer;
  readonly enter: (side: Side, type: WaitingType, price: number) => void;
  readonly grip: Grip;
}

export interface PairFacts extends DraftFacts {
  readonly tickValue: number;
  /** Why the pair cannot be sent now, empty when it can. */
  readonly obstacle: string;
  readonly enter: (upper: number, lower: number) => void;
  readonly upperGrip: Grip;
  readonly lowerGrip: Grip;
}

export function draftRow(price: number, facts: PriceDraftFacts): Row {
  const { grid, quantity, buy, sell, grip, enter, isBusy } = facts;
  const entryKey = (side: Side, offer: Offer): ChipKey => ({
    ...offerTexts(side, offer, quantity, priceText(price, grid)),
    look: side === 1 ? "buy" : "sell",
    obstacle: isBusy ? WAITING : offer.obstacle,
    press: () => enter(side, offer.type, price),
  });
  return {
    ...planned(DRAFT_ROW, price, null, facts),
    // Without an order yet there is nothing to name but the price.
    name: priceText(price, grid),
    priceText: "",
    amount: "",
    keys: [entryKey(1, buy), entryKey(-1, sell), removeKey("Remove this price", facts)],
    grip,
  };
}

export function pairRows({ upper, lower }: PairDraft, facts: PairFacts): readonly Row[] {
  const { grid, quantity, tickValue, enter, isBusy, obstacle } = facts;
  // Each of the two is the stop of the other one.
  const amount = `risk ${moneyText(riskOf(upper, lower, quantity, tickValue))}`;
  const setKey: ChipKey = {
    text: "Set both",
    title: "Send both orders",
    look: "plain",
    obstacle: isBusy ? WAITING : obstacle,
    press: () => enter(upper, lower),
  };
  return [
    {
      ...planned("pair-upper", upper, -1, facts),
      name: entryName(1, "STP", quantity),
      priceText: priceText(upper, grid),
      amount,
      keys: [setKey, removeKey("Remove both lines", facts)],
      grip: facts.upperGrip,
    },
    {
      ...planned("pair-lower", lower, 1, facts),
      name: entryName(-1, "STP", quantity),
      priceText: priceText(lower, grid),
      amount,
      keys: [],
      grip: facts.lowerGrip,
    },
  ];
}

type Frame = Omit<Row, "name" | "priceText" | "amount" | "keys" | "grip">;

function planned(key: string, price: number, side: Row["side"], { isBusy }: DraftFacts): Frame {
  const stroke: Stroke = { price, dash: "dashed", isThin: false, label: "hollow" };
  const state = isBusy ? "pending" : "calm";
  return { key, kind: "draft", tone: "entry", price, side, strokes: [stroke], isPriceShown: false, state, hint: "" };
}

/** What a key says and what a press on it does. A stop against the position takes the place of all its stops, a limit is its target. */
function offerTexts(side: Side, { type, intent }: Offer, quantity: number, at: string): Pick<ChipKey, "text" | "title"> {
  if (intent === "open" || intent === "add") {
    const text = entryName(side, type, quantity);
    return { text, title: `${text} at ${at}` };
  }
  if (intent === "target") return { text: "Set target", title: `Set the target of the position at ${at}` };
  const way = `Exit with a stop at ${at}`;
  if (intent === "exit") return { text: "Exit at stop", title: way };
  return { text: "Reverse at stop", title: `${way} and ${side === 1 ? "buy" : "sell"} ${quantity} there` };
}

const entryName = (side: Side, type: WaitingType, quantity: number): string =>
  `${lineName({ role: "entry", side, type })} ${quantity}`;

function removeKey(title: string, { remove }: DraftFacts): ChipKey {
  return { text: "×", title, look: "close", obstacle: "", press: remove };
}
