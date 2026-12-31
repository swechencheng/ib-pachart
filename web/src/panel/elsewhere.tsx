/** A trade in a symbol that is not on the charts would be forgotten: its name stands here and brings it back. */

import { computed } from "@preact/signals";
import type { JSX } from "preact";
import { server } from "../net/api.ts";
import { positionName } from "./names.ts";
import { painted } from "./painted.ts";
import { instrumentOf } from "./shown_contract.ts";

export const others = computed<readonly { readonly symbol: string; readonly words: string }[]>(() => {
  const [trade, shown] = [painted.trade.value, painted.market.value?.symbol];
  if (trade === null || shown === undefined) return [];
  const symbols = new Set([...trade.positions, ...trade.groups, ...trade.armed].map(({ symbol }) => symbol));
  symbols.delete(shown);
  // A symbol that is not set up any more has no chart; the desk warns of what is left in it.
  const reachable = [...symbols].filter((symbol) => instrumentOf(symbol) !== null);
  return reachable.map((symbol) => {
    const open = trade.positions.filter((position) => position.symbol === symbol);
    const what = open.map(({ quantity }) => positionName(quantity).toLowerCase()).join(", ");
    return { symbol, words: `${symbol} ${what || "orders"}` };
  });
});

export function Elsewhere(): JSX.Element | null {
  if (others.value.length === 0) return null;
  return (
    <p class="elsewhere">
      Also open{" "}
      {others.value.map(({ symbol, words }) => (
        <button key={symbol} type="button" title={`Show ${symbol}`} onClick={() => server().watch(symbol)}>
          {words}
        </button>
      ))}
    </p>
  );
}
