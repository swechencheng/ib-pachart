/** A page without its first chart would be black and silent. It says what it is waiting for. */

import type { JSX } from "preact";
import { market } from "../state.ts";
import { lasting } from "./lasting.ts";
import { linkInfo } from "./link_state.ts";

/** Usually the chart is there long before. */
const PATIENCE_MS = 1000;

const isLate = lasting(() => market.value === null, PATIENCE_MS);

export function Waiting(): JSX.Element | null {
  if (!isLate.value) return null;
  const { text, reason } = linkInfo.value;
  return (
    <p class="waiting">
      <b>{text}</b>
      {reason}
    </p>
  );
}
