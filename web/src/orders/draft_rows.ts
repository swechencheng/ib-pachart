/** Orders that do not exist yet: a price the trader is choosing, and the two prices of a breakout pair. */

import { moneyText, priceText } from "../format.ts";
import type { InstrumentInfo, Side } from "../protocol.ts";
import type { PairDraft } from "../state.ts";
import { riskOf } from "../trade/intent.ts";
import { lineName } from "../trade/lines.ts";
import type { ChipKey, Grip, Row, Stroke } from "./rows.ts";

/** The key of the row with the single price. */
export const DRAFT_ROW = "draft";

type WaitingType = "STP" | "LMT";

interface DraftFacts {
  readonly grid: Pick<InstrumentInfo, "tickSize" | "decimals">;
  readonly quantity: number;
  /** Why no order can be sent now, empty when one can. */
  readonly obstacle: string;
  /** A command of this draft is on its way. */
  readonly isBusy: boolean;
  readonly remove: () => void;
}

export interface PriceDraftFacts extends DraftFacts {
  readonly buyType: WaitingType;
  readonly sellType: WaitingType;
  readonly enter: (side: Side, type: WaitingType, price: number) => void;
  readonly grip: Grip;
}

export interface PairFacts extends DraftFacts {
  readonly tickValue: number;
  readonly enter: (upper: number, lower: number) => void;
  readonly upperGrip: Grip;
  readonly lowerGrip: Grip;
}

export function draftRow(price: number, facts: PriceDraftFacts): Row {
  const { grid, quantity, buyType, sellType, grip, enter } = facts;
  const entryKey = (side: Side, type: WaitingType): ChipKey => {
    const text = entryName(side, type, quantity);
    const press = (): void => enter(side, type, price);
    return { text, title: facts.obstacle || `${text} at ${priceText(price, grid)}`, look: side === 1 ? "buy" : "sell", isOff: isOff(facts), press };
  };
  return {
    ...planned(DRAFT_ROW, price, null, facts),
    // Without an order yet there is nothing to name but the price.
    name: priceText(price, grid),
    priceText: "",
    amount: "",
    keys: [entryKey(1, buyType), entryKey(-1, sellType), removeKey("Remove this price", facts)],
    grip,
  };
}

export function pairRows({ upper, lower }: PairDraft, facts: PairFacts): readonly Row[] {
  const { grid, quantity, tickValue, enter } = facts;
  // Each of the two is the stop of the other one.
  const amount = `risk ${moneyText(riskOf(upper, lower, quantity, tickValue))}`;
  const press = (): void => enter(upper, lower);
  const setKey: ChipKey = { text: "Set both", title: facts.obstacle || "Send both orders", look: "plain", isOff: isOff(facts), press };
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

const isOff = ({ obstacle, isBusy }: DraftFacts): boolean => obstacle !== "" || isBusy;

const entryName = (side: Side, type: WaitingType, quantity: number): string =>
  `${lineName({ role: "entry", side, type })} ${quantity}`;

function removeKey(title: string, { remove }: DraftFacts): ChipKey {
  return { text: "×", title, look: "close", isOff: false, press: remove };
}
