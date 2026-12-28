/** The warnings at the lower edge of the panel, each with the keys that answer it. */

import type { JSX } from "preact";
import { cancelStrangers, flatten, keepPosition, overrideLimits, protect } from "../trade/actions.ts";
import { ClosedElsewhere } from "./closed_elsewhere.tsx";
import { CommandKey } from "./command_key.tsx";
import { linkObstacle, serverObstacle } from "./obstacles.ts";
import { painted } from "./painted.ts";
import { Settling } from "./settling.tsx";
import { groupOf } from "./shown_contract.ts";
import { type Warning, warnings } from "./warnings.ts";

export function Alerts(): JSX.Element | null {
  if (warnings.value.length === 0) return null;
  return (
    <section class="alerts" aria-label="Warnings">
      {warnings.value.map((warning, place, all) => (
        <div key={boxOf(warning, all.slice(0, place))} class="alert" data-level={warning.level}>
          <p role="alert">{warning.text}</p>
          <Answers {...warning} />
        </div>
      ))}
    </section>
  );
}

/** The name of a box. It stays on the page as long as its name does, and only then a press that is under way still counts.
 *  Before the break the symbols of a warning end one by one, and its key does the same for all: they are not in the name. */
function boxOf({ kind, level, subject, missing }: Warning, above: readonly Warning[]): string {
  if (kind !== "flatten") return `${kind}-${subject}-${missing?.contractId ?? ""}`;
  return `${kind}-${level}-${above.filter((other) => other.kind === kind && other.level === level).length}`;
}

function Answers({ kind, subject, orderIds, missing }: Warning): JSX.Element | null {
  switch (kind) {
    case "unprotected":
      return (
        <div class="alert-keys">
          <CommandKey obstacle={linkObstacle.value} hint="Places a stop and a target as chosen in the ticket" read={() => () => protect(subject)}>
            Protect now
          </CommandKey>
          <CloseKey symbol={groupOf(subject)?.symbol} />
        </div>
      );
    case "overdue":
      return <CloseKey symbol={groupOf(subject)?.symbol} />;
    case "opposed":
    case "retired":
      return <CloseKey symbol={subject} />;
    case "unknown":
      return <Settling groupId={subject} />;
    case "stranger":
      return <StrangersKey orderIds={orderIds} />;
    case "flatten": // in the break there is nothing to keep any more: what is still open could not be closed
      return painted.trade.value?.flatten == null ? null : <KeepKey keep />;
    case "kept":
      return <KeepKey keep={false} />;
    case "blocked":
      return <OverrideKey />;
    case "mismatch": // what the account holds besides our trades is the business of whoever has bought it
      return missing === null ? null : <ClosedElsewhere missing={missing} />;
    case "roll": // the header has the key for it, which works as soon as the trades of this warning are closed
      return null;
  }
}

/** Closes everything in a symbol. There is none when the trade of the warning has just ended. */
function CloseKey({ symbol }: { readonly symbol: string | undefined }): JSX.Element | null {
  if (symbol === undefined) return null;
  return (
    <CommandKey obstacle={linkObstacle.value} hint={`Closes everything in ${symbol} and cancels its entries`} read={() => () => flatten(symbol)}>
      Close
    </CommandKey>
  );
}

/** The desk leaves these orders alone. There are none in the alert while they are being cancelled. */
function StrangersKey({ orderIds }: { readonly orderIds: readonly number[] }): JSX.Element {
  const obstacle = linkObstacle.value || (orderIds.length === 0 ? "They are being cancelled already." : "");
  return (
    <div class="alert-keys below-text">
      <CommandKey obstacle={obstacle} read={() => () => cancelStrangers(orderIds)}>
        Cancel them
      </CommandKey>
    </div>
  );
}

/** It counts for all symbols, also where their warnings say different things and stand apart. */
function KeepKey({ keep }: { readonly keep: boolean }): JSX.Element {
  const isForSeveral = (painted.trade.value?.alerts ?? []).filter(({ kind }) => kind === "flatten").length > 1;
  return (
    <CommandKey obstacle={serverObstacle.value} read={() => () => keepPosition(keep)}>
      {!keep ? "Close as planned" : isForSeveral ? "Keep positions" : "Keep position"}
    </CommandKey>
  );
}

function OverrideKey(): JSX.Element | null {
  if (painted.trade.value?.limits.canOverride !== true) return null;
  return (
    <CommandKey obstacle={serverObstacle.value} hint="The limits of the day do not count any more until tomorrow" read={() => overrideLimits}>
      Trade on today
    </CommandKey>
  );
}
