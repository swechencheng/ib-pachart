/** Dollars where there is little room. */

import { moneyText, resultText } from "../format.ts";

/** From here on cents only take room. */
const LARGE = 100;

/** An amount without a sign: "$23.75", "$1250". */
export function shortMoney(dollars: number): string {
  return shortened(dollars, moneyText);
}

/** A result with its sign: "+$47.50", "−$1250". */
export function shortResult(dollars: number): string {
  return shortened(dollars, resultText);
}

/**
 * `Math.round` alone would make −122.5 to −122, and an average entry brings a loss of 422.5 as 422.4999999. Both would be a
 * dollar less than the risk that was taken.
 */
function shortened(dollars: number, write: (dollars: number) => string): string {
  const size = Number(Math.abs(dollars).toFixed(2));
  return size < LARGE ? write(dollars) : write(Math.sign(dollars) * Math.round(size)).replace(".00", "");
}
