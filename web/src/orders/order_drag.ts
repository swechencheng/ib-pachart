/** Pulls an order line to another price: nothing is sent before the pointer lets go, and then once. */

import { computed, type ReadonlySignal, signal } from "@preact/signals";
import { ask, bid, lastPrice, notify, trade } from "../state.ts";
import { moveLine } from "../trade/actions.ts";
import type { OrderLine } from "../trade/lines.ts";
import { objectionTo } from "./objection.ts";
import { type Held, inHand } from "./order_rows.ts";
import type { Grip } from "./rows.ts";
import type { Wishes } from "./wishes.ts";
import { bracketsOf } from "./worth.ts";

export interface OrderDrag {
  readonly held: ReadonlySignal<Held | null>;
  /** Why the line in the hand may not be dropped where it is; it changes with the market too. */
  readonly objection: ReadonlySignal<string>;
  gripOf(line: OrderLine): Grip;
}

export function createOrderDrag(lines: ReadonlySignal<readonly OrderLine[]>, wishes: Wishes): OrderDrag {
  const held = signal<Held | null>(null);
  const line = computed(() => inHand(lines.value, held.value));
  const objection = computed(() => {
    if (line.value === null || held.value === null) return "";
    const prices = { last: lastPrice.value, bid: bid.value, ask: ask.value };
    return objectionTo(line.value, held.value.price, prices, bracketsOf(line.value, trade.value?.groups ?? []));
  });

  /** The first of the orders that is not on its way to `price` yet, by its present goal. */
  const otherGoal = ({ orderIds }: OrderLine, price: number): number | null | undefined => {
    const goals = lines.peek().flatMap((item) =>
      item.orderIds
        .filter((id) => orderIds.includes(id))
        .map((id) => wishes.prices.peek().get(id) ?? item.asked ?? item.price),
    );
    return goals.find((goal) => goal !== price);
  };

  const drop = (): void => {
    const [grabbed, moved, why] = [held.peek(), line.peek(), objection.peek()];
    held.value = null;
    if (grabbed === null || moved === null) return;
    if (why !== "") {
      notify("warn", why);
      return;
    }
    const goal = otherGoal(moved, grabbed.price);
    if (goal === undefined) return;
    // Told where the order is going now, `moveLine` also sends it back to the price the broker still has.
    wishes.add(moved.orderIds, grabbed.price, moveLine({ ...moved, asked: goal }, grabbed.price));
  };

  return {
    held,
    objection,
    gripOf: ({ key, orderIds }) => ({
      move(price) {
        held.value = { key, orderIds, price };
      },
      drop,
      cancel() {
        held.value = null;
      },
    }),
  };
}
