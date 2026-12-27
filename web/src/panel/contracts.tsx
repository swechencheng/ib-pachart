/** How many contracts the next entry has. */

import { computed } from "@preact/signals";
import type { JSX } from "preact";
import { chosenQuantity } from "../settings.ts";
import { trade } from "../state.ts";
import { quantityNow } from "../trade/actions.ts";
import { Field } from "./field.tsx";
import { quantityProblem } from "./inputs.ts";

const quantity = computed(quantityNow);
const most = computed(() => trade.value?.limits.maxContracts ?? 1);
const isLeast = computed(() => quantity.value <= 1);
const isMost = computed(() => quantity.value >= most.value);

export function Contracts(): JSX.Element {
  return (
    <>
      <span>Contracts</span>
      <div class="stepper">
        <button type="button" aria-label="One contract less" disabled={isLeast} onClick={() => add(-1)}>
          −
        </button>
        <Field
          label="Contracts"
          counts="at once"
          value={quantity}
          write={String}
          read={readContracts}
          step={(from, by) => allowed(from + by)}
          apply={choose}
          onWrong={(isWrong) => (quantityProblem.value = isWrong ? `Contracts: a number from 1 to ${most.peek()}.` : "")}
        />
        <button type="button" aria-label="One contract more" disabled={isMost} onClick={() => add(1)}>
          +
        </button>
      </div>
    </>
  );
}

function add(more: number): void {
  const next = allowed(quantity.peek() + more);
  if (next !== null) choose(next);
}

function choose(contracts: number): void {
  const account = trade.peek()?.account;
  if (account !== undefined) chosenQuantity.value = { ...chosenQuantity.peek(), [account]: contracts };
}

function readContracts(text: string): number | null {
  const typed = text.trim();
  return /^\d+$/.test(typed) ? allowed(Number(typed)) : null;
}

const allowed = (contracts: number): number | null => (contracts >= 1 && contracts <= most.peek() ? contracts : null);
