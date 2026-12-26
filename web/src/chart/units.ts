/** The prices of the instrument on the charts: how large a tick is and how a price is written. */

import { priceText } from "../format.ts";
import { market } from "../state.ts";
import type { Grid } from "./look.ts";

/** Until the server has named an instrument there are no bars either. */
const UNKNOWN: Grid = { tickSize: 0.25, decimals: 2 };

export const grid = (): Grid => market.peek()?.instrument ?? UNKNOWN;
export const tickSize = (): number => grid().tickSize;
export const textOf = (ticks: number): string => priceText(ticks, grid());
