import type { JSX } from "preact";
import { server } from "../net/api.ts";
import { wantedSymbol } from "../net/line.ts";
import { hello, market } from "../state.ts";

interface Props {
  readonly onPick?: () => void;
}

/** The pressed key is always the symbol on the chart, because that is what is traded. The next one is marked until it is there. */
export function SymbolKeys({ onPick }: Props): JSX.Element {
  const shown = market.value?.symbol;
  const pick = (symbol: string): void => {
    server().watch(symbol);
    onPick?.();
  };
  return (
    <div class="symbols" role="group" aria-label="Symbol">
      {hello.value?.instruments.map(({ symbol, name }) => (
        <button
          key={symbol}
          type="button"
          title={name}
          aria-pressed={symbol === shown}
          data-coming={symbol !== shown && symbol === wantedSymbol.value}
          onClick={() => pick(symbol)}
        >
          {symbol}
        </button>
      ))}
    </div>
  );
}
