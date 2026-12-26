/** The warnings at the lower edge of the panel, each with the keys that answer it. */

import type { JSX } from "preact";
import type { Trade } from "../protocol.ts";
import { flatten, keepPosition, overrideLimits, protect, rollNow } from "../trade/actions.ts";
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
      {warnings.value.map((warning) => (
        <div key={`${warning.kind}-${warning.subject}`} class="alert" data-level={warning.level}>
          <p role="alert">{warning.text}</p>
          <Answers {...warning} />
        </div>
      ))}
    </section>
  );
}

function Answers({ kind, subject }: Warning): JSX.Element | null {
  switch (kind) {
    case "unprotected":
      return (
        <div class="alert-keys">
          <CommandKey obstacle={linkObstacle.value} hint="Places a stop and a target as chosen in the ticket" read={() => () => protect(subject)}>
            Protect now
          </CommandKey>
          <CloseKey groupId={subject} />
        </div>
      );
    case "overdue":
      return <CloseKey groupId={subject} />;
    case "unknown":
      return <Settling groupId={subject} />;
    case "roll":
      return <RollKey symbol={subject} />;
    case "flatten":
      return <KeepKey keep />;
    case "kept":
      return <KeepKey keep={false} />;
    case "blocked":
      return <OverrideKey />;
    case "mismatch":
      return null;
  }
}

/** Closes everything in the symbol of the group. */
function CloseKey({ groupId }: { readonly groupId: string }): JSX.Element | null {
  const symbol = groupOf(groupId)?.symbol;
  if (symbol === undefined) return null;
  return (
    <CommandKey obstacle={linkObstacle.value} hint={`Closes everything in ${symbol} and cancels its entries`} read={() => () => flatten(symbol)}>
      Close
    </CommandKey>
  );
}

function RollKey({ symbol }: { readonly symbol: string }): JSX.Element {
  const held = isEmpty(painted.trade.value, symbol) ? "" : `It works as soon as the position and the orders in ${symbol} are gone.`;
  return (
    <CommandKey obstacle={serverObstacle.value || held} read={() => () => rollNow(symbol)}>
      Roll now
    </CommandKey>
  );
}

function isEmpty(trade: Trade | null, symbol: string): boolean {
  return trade !== null && ![...trade.positions, ...trade.groups].some((item) => item.symbol === symbol);
}

function KeepKey({ keep }: { readonly keep: boolean }): JSX.Element {
  return (
    <CommandKey obstacle={serverObstacle.value} read={() => () => keepPosition(keep)}>
      {keep ? "Keep position" : "Close as planned"}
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
