/** The account holds fewer contracts than the desk: the trader has closed them in TWS or in IBKR's app, and tells the desk at what price. */

import { useSignal } from "@preact/signals";
import type { JSX } from "preact";
import { priceText } from "../format.ts";
import type { Group, InstrumentInfo, Missing, Position } from "../protocol.ts";
import { lastPrice, market } from "../state.ts";
import { closedElsewhere } from "../trade/actions.ts";
import { CommandKey } from "./command_key.tsx";
import { Field } from "./field.tsx";
import { linkObstacle } from "./obstacles.ts";
import { painted } from "./painted.ts";
import { complaintAbout, readPriceNear, stepPrice } from "./prices.ts";
import { instrumentOf } from "./shown_contract.ts";

export function ClosedElsewhere({ missing }: { readonly missing: Missing }): JSX.Element | null {
  const isAsking = useSignal(false);
  const { positions = [], groups = [] } = painted.trade.value ?? {};
  const isMeant = ({ contractId }: Position | Group): boolean => contractId === missing.contractId;
  const position = positions.find(isMeant); // none when the reversal of that trade has been filled: the two make zero
  const symbol = position?.symbol ?? groups.find(isMeant)?.symbol;
  const instrument = symbol === undefined ? null : instrumentOf(symbol);
  if (instrument === null) return null;
  return (
    <>
      {isAsking.value && <PriceForm missing={missing} position={position} instrument={instrument} />}
      <div class="alert-keys below-text">
        <button type="button" class="plain-key" aria-expanded={isAsking.value} onClick={() => (isAsking.value = !isAsking.value)}>
          It was closed elsewhere
        </button>
      </div>
    </>
  );
}

interface FormProps {
  readonly missing: Missing;
  readonly position: Position | undefined;
  readonly instrument: InstrumentInfo;
}

/** How many is not for the trader to say: it is what the account lacks. The price begins with that of the market. */
function PriceForm({ missing, position, instrument }: FormProps): JSX.Element {
  const { contractId, quantity } = missing;
  const price = useSignal(marketPrice(contractId));
  const isWrong = useSignal(false);
  const objection = isWrong.value ? complaintAbout(instrument) : price.value === null ? "Type the price first." : "";
  return (
    <div class="fill-form in-lines">
      <span>{`${quantity} ${quantity === 1 ? "contract" : "contracts"} closed at`}</span>
      <Field
        label="Price at which it was closed"
        counts="at once"
        value={price}
        write={(ticks) => priceText(ticks, instrument)}
        read={(text) => readPriceNear(text, instrument, marketPrice(contractId) ?? position?.average ?? null)}
        step={stepPrice}
        apply={(ticks) => (price.value = ticks)}
        onWrong={(is) => (isWrong.value = is)}
      />
      <CommandKey
        obstacle={linkObstacle.value || objection}
        meaning={`${quantity}`}
        read={() => {
          const ticks = price.peek();
          return ticks === null ? null : () => closedElsewhere(missing, ticks);
        }}
      >
        {quantity < Math.abs(position?.quantity ?? 0) ? "Book it and reduce its orders" : "Book it and cancel its orders"}
      </CommandKey>
    </div>
  );
}

/** Only the contract on the charts has one. */
function marketPrice(contractId: number): number | null {
  return market.peek()?.contract.id === contractId ? lastPrice.peek() : null;
}
