/** The one thing that the line below the chart of a phone says besides the position: the worst of what there is. */

import { computed } from "@preact/signals";
import { isPanelOpen } from "../state.ts";
import { backgroundWords } from "../ui/account.tsx";
import { lasting } from "../ui/lasting.ts";
import { PATIENCE_MS } from "../ui/stale.tsx";
import { others } from "./elsewhere.tsx";
import { painted } from "./painted.ts";
import { warnings } from "./warnings.ts";

export interface BarNote {
  readonly text: string;
  /** Null for what is only good to know. */
  readonly level: "bad" | "warn" | null;
}

/** Nothing can be changed, and what is known of the orders is old. */
const isCutOff = lasting(() => painted.linkObstacle.value !== "", PATIENCE_MS);

/** Whether nothing speaks against the words that there is no position. While the panel is open, only the panel may say what does. */
export const isFlat = computed(() => !isCutOff.value && painted.trade.value?.positions.length === 0 && warnings.value.length === 0);

/** Entries that go out by themselves when their bar closes. Until then the chart does not show them. */
const armedHere = computed(() => painted.trade.value?.armed.filter(({ symbol }) => symbol === painted.market.value?.symbol) ?? []);

/** What the open panel tells itself. */
const own = computed(() =>
  isPanelOpen.value ? { warnings: [], armed: [], others: [] } : { warnings: warnings.value, armed: armedHere.value, others: others.value },
);

export const barNote = computed<BarNote | null>(() => {
  const isAway = isCutOff.value; // also read while the panel is open: its time would begin anew when the panel closes
  const other = painted.trade.value?.other ?? null;
  const background = other === null ? null : ({ text: backgroundWords(other), level: other.isBad ? "bad" : null } as const);
  const armed = own.value.armed.map(({ side, quantity }) => `${side === 1 ? "buy" : "sell"} ${quantity}`).join(", ");
  const elsewhere = own.value.others.map(({ words }) => words).join(", ");
  const byImportance = [
    isAway && !isPanelOpen.value ? ({ text: painted.linkObstacle.value, level: "bad" } as const) : null,
    warningOf("bad"),
    background?.level === "bad" ? background : null,
    warningOf("warn"),
    armed === "" ? null : { text: `Armed to ${armed} when the bar closes`, level: null },
    elsewhere === "" ? null : { text: elsewhere, level: null },
    background,
  ];
  return byImportance.find((note) => note !== null) ?? null;
});

function warningOf(level: "bad" | "warn"): BarNote | null {
  const found = own.value.warnings.find((warning) => warning.level === level);
  return found === undefined ? null : { text: found.text, level };
}
