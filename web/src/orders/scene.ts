/** Turns the state of the page into the rows on the chart, always for the contract the chart shows. */

import { computed, type ReadonlySignal } from "@preact/signals";
import { resultText } from "../format.ts";
import { isReversing } from "../settings.ts";
import { lastPrice, market, position, preview, trade } from "../state.ts";
import { cancelLine, quantityNow } from "../trade/actions.ts";
import { type OrderLine, orderLines, resultAt } from "../trade/lines.ts";
import { type Busy, createBusy } from "./busy.ts";
import { createDrafts } from "./drafts.ts";
import { createOrderDrag } from "./order_drag.ts";
import { orderRows } from "./order_rows.ts";
import { positionRow, previewRows, previewTints, type Tint } from "./preview_rows.ts";
import { linkObstacle } from "./readiness.ts";
import type { Row } from "./rows.ts";
import { createWishes, type Wishes, withWishes } from "./wishes.ts";

export interface Scene {
  readonly rows: ReadonlySignal<readonly Row[]>;
  readonly tints: ReadonlySignal<readonly Tint[]>;
  dispose(): void;
}

type Rows = ReadonlySignal<readonly Row[]>;

export function createScene(): Scene {
  const busy = createBusy();
  const wishes = createWishes();
  const layers: readonly Rows[] = [positions(), orders(wishes, busy), createDrafts(busy), previews()];
  return {
    rows: computed(() => layers.flatMap((layer) => layer.value)),
    tints: computed(() => (preview.value === null || market.value === null ? [] : previewTints(preview.value, previewFacts()))),
    dispose: wishes.dispose,
  };
}

function positions(): Rows {
  // A signal of its own: the running result changes with every price, the row does not.
  const result = computed(() => {
    const [open, last, tickValue] = [position.value, lastPrice.value, market.value?.instrument.tickValue];
    return open === null || last === null || tickValue === undefined ? "" : resultText(resultAt(open, last, tickValue));
  });
  return computed(() => {
    const [open, grid] = [position.value, market.value?.instrument];
    return open === null || grid === undefined ? [] : [positionRow(open, grid, result)];
  });
}

function orders(wishes: Wishes, busy: Busy): Rows {
  const groups = computed(() => withWishes(trade.value?.groups ?? [], wishes.prices.value));
  const lines = computed(() => {
    const contractId = market.value?.contract.id;
    return contractId === undefined ? [] : orderLines(groups.value, contractId);
  });
  const drag = createOrderDrag(groups, lines, wishes);
  const idsOf = ({ orderIds }: OrderLine): readonly string[] => orderIds.map((id) => `order-${id}`);
  return computed(() => {
    const grid = market.value?.instrument;
    if (grid === undefined || lines.value.length === 0) return [];
    return orderRows(lines.value, {
      grid,
      tickValue: grid.tickValue,
      groups: groups.value,
      position: position.value,
      held: drag.held.value,
      objection: drag.objection.value,
      obstacle: linkObstacle.value,
      isBusy: (line) => idsOf(line).some((id) => busy.has(id)),
      cancel: (line) => void busy.run(idsOf(line), () => cancelLine(line)),
      gripOf: drag.gripOf,
    });
  });
}

function previews(): Rows {
  return computed(() => {
    const grid = market.value?.instrument;
    if (preview.value === null || grid === undefined) return [];
    const { tickValue } = grid;
    return previewRows(preview.value, { grid, tickValue, quantity: quantityNow(), ...previewFacts() });
  });
}

const previewFacts = () => ({ position: position.value, isReversing: isReversing.value });
