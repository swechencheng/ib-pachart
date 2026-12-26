/** Orders at prices of the trader's choice. While the ticket is open, its prices are lines on the chart too. */

import { computed } from "@preact/signals";
import type { JSX } from "preact";
import { isPriceTicketOpen } from "../settings.ts";
import { draftPrice, lastPrice } from "../state.ts";
import { Breakout } from "./breakout.tsx";
import { faceOf } from "./faces.ts";
import { Field } from "./field.tsx";
import { priceProblem } from "./inputs.ts";
import { OrderKey } from "./order_key.tsx";
import { priceComplaint, readPrice, stepPrice, writePrice } from "./prices.ts";
import { useProposal } from "./proposal.ts";

/** What is wrong with the price for one of the keys, else what they risk. */
const hint = computed<string>(() => {
  const [buy, sell] = [faceOf("price", 1), faceOf("price", -1)];
  const objection = buy.objection.value || sell.objection.value;
  if (objection !== "") return objection;
  const [toBuy, toSell] = [buy.risk.value, sell.risk.value];
  if (toBuy !== "" && toSell !== "") return `Risk ${toBuy} to buy, ${toSell} to sell`;
  return toBuy === toSell ? "" : `Risk ${toBuy}${toSell}`;
});

export function PriceTicket(): JSX.Element {
  const isOpen = isPriceTicketOpen.value;
  return (
    <>
      <button type="button" class="fold-key" aria-expanded={isOpen} onClick={() => (isPriceTicketOpen.value = !isOpen)}>
        Order at a price
      </button>
      {isOpen && <AtPrice />}
      {isOpen && <Breakout />}
    </>
  );
}

function AtPrice(): JSX.Element {
  useProposal(
    () => (draftPrice.value ??= lastPrice.value),
    () => (draftPrice.value = null),
  );
  return (
    <>
      <span>Price</span>
      <Field
        label="Price of the order"
        counts="at once"
        value={draftPrice}
        write={writePrice}
        read={readPrice}
        step={stepPrice}
        apply={(price) => (draftPrice.value = price)}
        start={() => lastPrice.value}
        onWrong={(isWrong) => (priceProblem.value = isWrong ? priceComplaint() : "")}
      />
      <div class="key-pair">
        <OrderKey kind="price" side={1} />
        <OrderKey kind="price" side={-1} />
      </div>
      <p class="ticket-hint">{hint}</p>
    </>
  );
}
