/** What every entry uses, and the entries that need no signal bar. */

import type { JSX } from "preact";
import { Contracts } from "./contracts.tsx";
import { StopChoice, TargetChoice } from "./exit_choice.tsx";
import { OrderKey } from "./order_key.tsx";

export function Ticket(): JSX.Element {
  return (
    <section class="ticket" aria-label="Ticket">
      <Contracts />
      <StopChoice />
      <TargetChoice />
      <span>Market</span>
      <div class="key-pair">
        <OrderKey kind="market" side={1} />
        <OrderKey kind="market" side={-1} />
      </div>
    </section>
  );
}
