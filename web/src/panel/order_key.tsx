/** A key that sends an entry. Its texts and its state are bound to signals: a tick changes one text and renders nothing. */

import { useComputed } from "@preact/signals";
import type { JSX } from "preact";
import type { Side } from "../protocol.ts";
import { draftPrice } from "../state.ts";
import { disarm, enterAt, enterMarket, enterSignal } from "../trade/actions.ts";
import { type Face, faceOf } from "./faces.ts";
import { useFresh } from "./fresh.ts";
import type { KeyKind } from "./names.ts";
import { painted, shownOnPanel } from "./painted.ts";
import { usePointing } from "./pointing.ts";
import { type Deed, usePress } from "./press.ts";

interface OrderKeyProps {
  readonly kind: KeyKind;
  readonly side: Side;
}

export function OrderKey({ kind, side }: OrderKeyProps): JSX.Element {
  const face = faceOf(kind, side);
  const isPadKey = kind === "now" || kind === "close";
  const isFresh = useFresh(useComputed(() => [face.name.value, painted.market.value?.symbol, painted.trade.value?.account].join()));
  const isOff = useComputed(() => face.obstacle.value !== "");
  const isArmed = useComputed(() => face.armed.value.length > 0);
  const label = useComputed(() => labelOf(face, kind));
  const { forget, handlers: pointing } = usePointing(face.preview);
  const { isWaiting, handlers: press } = usePress(() => {
    if (isOff.peek() || isFresh.peek()) return null;
    const deed = deedOf(face, kind, side);
    return () => {
      forget();
      return deed();
    };
  });
  return (
    <button
      type="button"
      class="order-key"
      data-side={side === 1 ? "buy" : "sell"}
      data-when={isPadKey ? kind : undefined}
      data-size={isPadKey ? undefined : "slim"}
      data-fresh={isFresh}
      aria-label={label}
      aria-pressed={kind === "close" ? isArmed : undefined}
      aria-busy={isWaiting}
      disabled={isOff}
      title={face.obstacle}
      {...pointing}
      {...press}
    >
      <span class="order-key-name">{face.name}</span>
      {kind !== "price" && <span class="order-key-price">{face.price}</span>}
      {isPadKey && <span class="order-key-risk">{face.risk}</span>}
    </button>
  );
}

function labelOf({ name, price, risk, armed }: Face, kind: KeyKind): string {
  if (kind === "price") return name.value;
  const amount = risk.value === "" || armed.value.length > 0 ? risk.value : `risk ${risk.value}`;
  return [name.value, price.value, amount].filter((part) => part !== "").join(", ");
}

/** Everything the order needs is read now; what arrives before the key is let go does not change it any more. */
function deedOf({ armed, way }: Face, kind: KeyKind, side: Side): Deed {
  const waiting = armed.peek();
  if (waiting.length > 0) return () => Promise.all(waiting.map(({ id }) => disarm(id)));
  const shown = shownOnPanel();
  if (kind === "now" || kind === "close") return () => enterSignal(side, kind, shown);
  if (kind === "market") return () => enterMarket(side, shown);
  const [price, type] = [painted.draftPrice.peek(), way.peek() === "stop" ? "STP" : "LMT"] as const;
  return async () => {
    // The order's own line takes the place of the draft, unless the trader has moved on to another price.
    if (price !== null && (await enterAt(side, type, price, shown)) && draftPrice.peek() === price) draftPrice.value = null;
  };
}
