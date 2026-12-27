/** The living orders of the contract on the charts, one row for each line of the chart. */

import { computed } from "@preact/signals";
import type { JSX } from "preact";
import { useLayoutEffect, useMemo } from "preact/hooks";
import { priceText } from "../format.ts";
import { cancelObstacle, CLOSING, objectionTo } from "../orders/objection.ts";
import { isMovable } from "../orders/order_rows.ts";
import { createWishes, type Wishes } from "../orders/wishes.ts";
import { bracketsOf } from "../orders/worth.ts";
import { ask, bid, lastPrice, notify } from "../state.ts";
import { cancelLine, fillNow, moveLine } from "../trade/actions.ts";
import { lineName, type OrderLine, orderLines } from "../trade/lines.ts";
import { useAsSignal } from "./as_signal.ts";
import { CommandKey } from "./command_key.tsx";
import { Field } from "./field.tsx";
import { dayObstacle, linkObstacle, marketObstacle } from "./obstacles.ts";
import { listed, stateWords } from "./order_list.ts";
import { painted } from "./painted.ts";
import { readPrice, stepPrice, writePrice } from "./prices.ts";
import { shownGroups, shownInstrument } from "./shown_contract.ts";

const lines = computed(() => listed(orderLines(shownGroups.value, painted.market.value?.contract.id ?? 0)));

export function Orders(): JSX.Element | null {
  const wishes = useMemo(createWishes, []);
  useLayoutEffect(() => wishes.dispose, []);
  if (lines.value.length === 0) return null;
  return (
    <section class="orders" aria-label="Orders">
      {lines.value.map((line) => (
        <OrderRow key={line.key} line={line} wishes={wishes} />
      ))}
    </section>
  );
}

function OrderRow({ line, wishes }: { readonly line: OrderLine; readonly wishes: Wishes }): JSX.Element {
  const name = `${lineName(line)} ${line.quantity}`; // as on the chart
  const wish = wishes.prices.value.get(line.orderIds[0] ?? 0) ?? null;
  const state = stateWords(line, wish !== null);
  const isClosing = shownGroups.value.some((group) => group.isClosing && line.groupIds.includes(group.id));
  return (
    <div class="order-row" data-role={line.role} data-status={line.status} title={line.note || undefined}>
      <span class="order-words">
        <span class="order-name">{name}</span>
        <small class="order-state" title={confirmedText(line, wish ?? line.asked)}>
          {state}
        </small>
      </span>
      {line.role === "entry" && line.type !== "MKT" && state === "" && line.orderIds.length === 1 && <FillNow line={line} />}
      <OrderPrice name={name} line={line} wish={wish} wishes={wishes} isOff={linkObstacle.value !== "" || isClosing} />
      <CommandKey class="row-key" label={`Cancel ${name}`} obstacle={linkObstacle.value || (isClosing ? CLOSING : cancelObstacle(line))} read={() => () => cancelLine(line)}>
        ×
      </CommandKey>
    </div>
  );
}

/** What the broker still has while another price is on its way. */
function confirmedText({ price }: OrderLine, wanted: number | null): string | undefined {
  const instrument = shownInstrument.value;
  const isThere = price === null || wanted === null || price === wanted;
  return isThere || instrument === null ? undefined : `The broker still has ${priceText(price, instrument)}.`;
}

/** The desk takes the waiting order back before it sends the new one, so the key is off when that would be refused. */
function FillNow({ line: { orderIds, side } }: { readonly line: OrderLine }): JSX.Element {
  const [orderId = 0] = orderIds;
  const isAgainstPosition = (painted.position.value?.quantity ?? 0) * side < 0;
  const obstacle = marketObstacle.value || dayObstacle.value || (isAgainstPosition ? "There is a position in the other direction." : "");
  return (
    <CommandKey class="order-fill" obstacle={obstacle} hint="It becomes a market order" read={() => () => fillNow(orderId)}>
      Fill now
    </CommandKey>
  );
}

interface PriceProps {
  readonly name: string;
  readonly line: OrderLine;
  readonly wish: number | null;
  readonly wishes: Wishes;
  readonly isOff: boolean;
}

/** Where the order is going to be: a price that was just typed does not jump back until the server has it. */
function OrderPrice({ name, line, wish, wishes, isOff }: PriceProps): JSX.Element {
  const price = useAsSignal(wish ?? line.asked ?? line.price);
  if (line.type === "MKT") return <span class="order-market">at market</span>;
  return (
    <Field
      label={`Price of ${name}`}
      counts="at the end"
      value={price}
      isOff={isOff || !isMovable(line)}
      write={writePrice}
      read={readPrice}
      step={stepPrice}
      apply={(wished) => move(line, wished, wishes)}
    />
  );
}

function move(line: OrderLine, price: number, wishes: Wishes): void {
  const market = { last: lastPrice.peek(), bid: bid.peek(), ask: ask.peek() };
  const objection = objectionTo(line, price, market, bracketsOf(line, shownGroups.peek()));
  if (objection === "") wishes.add(line.orderIds, price, moveLine(line, price));
  else notify("warn", objection);
}
