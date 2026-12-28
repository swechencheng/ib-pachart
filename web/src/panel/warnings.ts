/** What the trader has to know or to decide, the worst first. */

import { computed } from "@preact/signals";
import { sentence } from "../format.ts";
import type { Alert, NoteLevel } from "../protocol.ts";
import { painted } from "./painted.ts";

export interface Warning extends Omit<Alert, "kind"> {
  /** `kept`: the position stays open over the break. `blocked`: a limit of the day has been reached. */
  readonly kind: Alert["kind"] | "kept" | "blocked";
}

const RANKS: Readonly<Record<NoteLevel, number>> = { bad: 0, warn: 1, info: 2, good: 2 };
const KEPT: Warning = { kind: "kept", subject: "", level: "info", text: "Open positions stay open over the break.", orderIds: [], missing: null };

export const warnings = computed<readonly Warning[]>(() => {
  const trade = painted.trade.value;
  if (trade === null) return [];
  const isKept = trade.flatten?.isKept === true;
  const alerts = trade.alerts.filter(({ kind }) => kind !== "flatten" || !isKept).toSorted((a, b) => RANKS[a.level] - RANKS[b.level]);
  const { blocked } = trade.day;
  return [
    ...alerts.map((alert) => ({ ...alert, text: sentence(alert.text) })),
    ...(isKept && trade.positions.length > 0 ? [KEPT] : []),
    ...(blocked === "" ? [] : [{ kind: "blocked", subject: "", level: "warn", text: sentence(blocked), orderIds: [], missing: null } as const]),
  ];
});
