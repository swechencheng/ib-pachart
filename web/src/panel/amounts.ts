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

function shortened(dollars: number, write: (dollars: number) => string): string {
  return Math.abs(dollars) < LARGE ? write(dollars) : write(Math.round(dollars)).replace(".00", "");
}
