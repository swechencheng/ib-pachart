/** What every entry uses, and the entries that need no signal bar. */

import type { JSX } from "preact";
import { Contracts } from "./contracts.tsx";
import { StopChoice, TargetChoice } from "./exit_choice.tsx";
import { OrderKey } from "./order_key.tsx";
import { PriceTicket } from "./price_ticket.tsx";

export function Ticket(): JSX.Element {
  return (
    <section class="ticket" aria-label="Ticket">
      <Contracts />
      <StopChoice />
      <TargetChoice />
      <div class="key-pair" role="group" aria-label="At the market">
        <OrderKey kind="market" side={1} />
        <OrderKey kind="market" side={-1} />
      </div>
      <PriceTicket />
    </section>
  );
}
