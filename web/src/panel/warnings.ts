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
    ...joined(alerts.map((alert) => ({ ...alert, text: sentence(alert.text) }))),
    ...(isKept && trade.positions.length > 0 ? [KEPT] : []),
    ...(blocked === "" ? [] : [{ kind: "blocked", subject: "", level: "warn", text: sentence(blocked), orderIds: [], missing: null } as const]),
  ];
});

/** The desk warns of every symbol that it closes before the break, but one key answers all of these warnings. Those that differ
 *  only in the symbol are shown as one: three of them would push the position with its "Close" out of sight. */
function joined(all: readonly Warning[]): readonly Warning[] {
  return all.flatMap((warning) => {
    const alike = all.filter((other) => isAlike(other, warning));
    if (alike.length < 2) return [warning];
    if (alike[0] !== warning) return [];
    const symbols = alike.map(({ subject }) => subject);
    const names = `${symbols.slice(0, -1).join(", ")} and ${symbols.at(-1)}`;
    return [{ ...warning, subject: symbols.join(" "), text: `${names} are ${fateOf(warning)}` }];
  });
}

function isAlike(one: Warning, other: Warning): boolean {
  return fateOf(one) !== "" && one.level === other.level && fateOf(one) === fateOf(other);
}

/** What happens to the symbol of a warning before the break. "" where the text is not of the kind "MES is ...", and where a
 *  second part of it goes on about "it": that cannot be said of several. */
function fateOf({ kind, subject, text }: Warning): string {
  const start = `${subject} is `;
  return kind === "flatten" && text.startsWith(start) && !text.includes(": ") ? text.slice(start.length) : "";
}
