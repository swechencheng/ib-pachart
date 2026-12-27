/** The broker does not know any more what became of some orders of a trade. The trader looks it up there and tells the desk. */

import { type Signal, useSignal } from "@preact/signals";
import type { JSX } from "preact";
import { priceText } from "../format.ts";
import type { InstrumentInfo, Leg } from "../protocol.ts";
import { lastPrice, market } from "../state.ts";
import { settle } from "../trade/actions.ts";
import { lineName } from "../trade/lines.ts";
import { CommandKey } from "./command_key.tsx";
import { Field } from "./field.tsx";
import { serverObstacle } from "./obstacles.ts";
import { complaintAbout, readPriceNear, stepPrice } from "./prices.ts";
import { groupOf, instrumentOf } from "./shown_contract.ts";

export function Settling({ groupId }: { readonly groupId: string }): JSX.Element | null {
  const isAsking = useSignal(false);
  const group = groupOf(groupId);
  if (group === null) return null;
  const legs = group.legs.filter((leg) => leg.status === "unknown");
  const instrument = instrumentOf(group.symbol);
  const canBeFilled = legs.length > 0 && instrument !== null;
  return (
    <>
      {isAsking.value && canBeFilled && (
        <FillForm key={legs.map(({ orderId }) => orderId).join()} groupId={groupId} legs={legs} instrument={instrument} />
      )}
      <div class="alert-keys">
        {canBeFilled && (
          <button type="button" class="plain-key" aria-expanded={isAsking.value} onClick={() => (isAsking.value = !isAsking.value)}>
            It was filled
          </button>
        )}
        <CommandKey obstacle={serverObstacle.value} hint="None of these orders was filled" read={() => () => settle(groupId, null, null)}>
          It is gone
        </CommandKey>
      </div>
    </>
  );
}

interface FormProps {
  readonly groupId: string;
  readonly legs: readonly Leg[];
  readonly instrument: InstrumentInfo;
}

/** Which order, and at what price. It begins with the price the order had. */
function FillForm({ groupId, legs, instrument }: FormProps): JSX.Element {
  const only = legs.length === 1 ? (legs[0] ?? null) : null;
  const chosen = useSignal(only);
  const price = useSignal(only === null ? null : priceOf(only));
  const isWrong = useSignal(false);
  const choose = (leg: Leg): void => {
    chosen.value = leg;
    price.value = priceOf(leg);
  };
  return (
    <div class="fill-form">
      {only === null && <OrderChoice legs={legs} chosen={chosen} choose={choose} instrument={instrument} />}
      <span>Filled at</span>
      <Field
        label="Price of the fill"
        counts="at once"
        value={price}
        write={(ticks) => priceText(ticks, instrument)}
        read={(text) => readPriceNear(text, instrument, nearestKnown(chosen.peek(), instrument))}
        step={stepPrice}
        apply={(ticks) => (price.value = ticks)}
        onWrong={(is) => (isWrong.value = is)}
      />
      <CommandKey
        obstacle={serverObstacle.value || objectionTo(chosen.value, price.value, isWrong.value ? complaintAbout(instrument) : "")}
        read={() => {
          const [leg, ticks] = [chosen.peek(), price.peek()];
          return leg === null ? null : () => settle(groupId, leg.orderId, ticks);
        }}
      >
        Save the fill
      </CommandKey>
    </div>
  );
}

const priceOf = ({ asked, price }: Leg): number | null => asked ?? price;

function objectionTo(leg: Leg | null, price: number | null, complaint: string): string {
  if (leg === null) return "Choose the order first.";
  return complaint || (price === null ? "Type the price of the fill first." : "");
}

/** A market order has no price of its own; then the market is a guide, when it is on the charts. */
function nearestKnown(leg: Leg | null, { symbol }: InstrumentInfo): number | null {
  const own = leg === null ? null : priceOf(leg);
  return own ?? (market.peek()?.symbol === symbol ? lastPrice.peek() : null);
}

interface ChoiceProps {
  readonly legs: readonly Leg[];
  readonly chosen: Signal<Leg | null>;
  readonly choose: (leg: Leg) => void;
  readonly instrument: InstrumentInfo;
}

function OrderChoice({ legs, chosen, choose, instrument }: ChoiceProps): JSX.Element {
  return (
    <div class="choice" role="group" aria-label="Which order was filled">
      {legs.map((leg) => {
        const price = priceOf(leg);
        return (
          <button key={leg.orderId} type="button" aria-pressed={chosen.value?.orderId === leg.orderId} onClick={() => choose(leg)}>
            {lineName(leg)}
            {price !== null && ` ${priceText(price, instrument)}`}
          </button>
        );
      })}
    </div>
  );
}
