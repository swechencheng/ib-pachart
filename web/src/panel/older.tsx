/**
 * What is still open or waiting in the contract before the roll. The charts show the new one, so nobody knows what the old
 * position is worth; it can be closed and its orders can be cancelled.
 */

import { computed } from "@preact/signals";
import type { JSX } from "preact";
import { priceText } from "../format.ts";
import { cancelObstacle } from "../orders/objection.ts";
import type { Group, InstrumentInfo, Position } from "../protocol.ts";
import { cancelLine, flatten } from "../trade/actions.ts";
import { closingObjection, tradesOf } from "../trade/closing.ts";
import { lineName, type OrderLine, orderLines } from "../trade/lines.ts";
import { CommandKey } from "./command_key.tsx";
import { positionName } from "./names.ts";
import { closeObstacle, linkObstacle, lostObstacle } from "./obstacles.ts";
import { listed, stateWords } from "./order_list.ts";
import { painted } from "./painted.ts";
import { shownGroups, shownInstrument } from "./shown_contract.ts";

interface Leftover {
  readonly contractId: number;
  readonly position: Position | null;
  readonly groups: readonly Group[];
}

const leftovers = computed<readonly Leftover[]>(() => {
  const [market, trade] = [painted.market.value, painted.trade.value];
  if (market === null || trade === null) return [];
  const isOlder = (item: Position | Group): boolean => item.symbol === market.symbol && item.contractId !== market.contract.id;
  const [positions, groups] = [trade.positions.filter(isOlder), trade.groups.filter(isOlder)];
  const contracts = new Set([...positions, ...groups].map((item) => item.contractId));
  return [...contracts].map((contractId) => ({
    contractId,
    position: positions.find((item) => item.contractId === contractId) ?? null,
    groups: groups.filter((item) => item.contractId === contractId),
  }));
});

export function OlderContract(): JSX.Element {
  const instrument = shownInstrument.value;
  return (
    <>
      {instrument !== null &&
        leftovers.value.map((leftover) => <Block key={leftover.contractId} instrument={instrument} {...leftover} />)}
    </>
  );
}

function Block({ position, contractId, groups, instrument }: Leftover & { readonly instrument: InstrumentInfo }): JSX.Element {
  return (
    <section class="older" aria-label={position?.contract ?? "Older contract"}>
      <div class="older-line">
        <OlderName position={position} instrument={instrument} />
        {position !== null && <CloseKey symbol={position.symbol} groups={groups} />}
      </div>
      {listed(orderLines(groups, contractId)).map((line) => (
        <OlderRow key={line.key} line={line} instrument={instrument} groups={groups} />
      ))}
    </section>
  );
}

function OlderName({ position, instrument }: { readonly position: Position | null; readonly instrument: InstrumentInfo }): JSX.Element {
  if (position === null) return <span class="older-name">Orders in an older contract</span>;
  return (
    <span class="older-name">
      <b>
        {positionName(position.quantity)} at {priceText(position.average, instrument)}
      </b>
      <small>{position.contract}, result unknown</small>
    </span>
  );
}

/** The desk closes a whole symbol at once, with what there is in the new contract. */
function CloseKey({ symbol, groups }: { readonly symbol: string; readonly groups: readonly Group[] }): JSX.Element {
  const isAlone = painted.position.value === null && shownGroups.value.length === 0;
  const name = isAlone ? "Close" : "Close all";
  const hint = isAlone ? "" : `Closes everything in ${symbol} and cancels its entries, also in ${painted.market.value?.contract.name}`;
  return (
    <CommandKey obstacle={linkObstacle.value || closeObstacle(groups)} hint={hint} meaning={name} read={() => () => flatten(symbol)}>
      {name}
    </CommandKey>
  );
}

interface RowProps {
  readonly line: OrderLine;
  readonly instrument: InstrumentInfo;
  readonly groups: readonly Group[];
}

function OlderRow({ line, instrument, groups }: RowProps): JSX.Element {
  const name = `${lineName(line)} ${line.quantity}`;
  const closing = lostObstacle(groups) || closingObjection(tradesOf(line, groups));
  const obstacle = linkObstacle.value || closing || cancelObstacle(line);
  const price = line.asked ?? line.price;
  return (
    <div class="older-row order-row" data-role={line.role} data-status={line.status} title={line.note || undefined}>
      <span class="order-words">
        <span class="order-name">{name}</span>
        <small class="order-state">{stateWords(line, false)}</small>
      </span>
      <span class="order-market">{price === null ? "at market" : priceText(price, instrument)}</span>
      <CommandKey class="row-key" label={`Cancel ${name}`} obstacle={obstacle} read={() => () => cancelLine(line)}>
        ×
      </CommandKey>
    </div>
  );
}
