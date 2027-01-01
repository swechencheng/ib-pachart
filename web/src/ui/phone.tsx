/** The phone shows the five-minute chart and one line above it. Everything that can be chosen is in a sheet behind that line. */

import { useSignal } from "@preact/signals";
import type { JSX } from "preact";
import { useId } from "preact/hooks";
import { hello, market } from "../state.ts";
import { SimulationMark } from "./account.tsx";
import { PhoneClock } from "./countdown.tsx";
import { LinkLamp } from "./link_lamp.tsx";
import { linkInfo } from "./link_state.ts";
import { Modal } from "./modal.tsx";
import { RollNote } from "./roll_note.tsx";
import { BarCountChoice, HoursChoice, LevelSwitches } from "./switches.tsx";
import { SymbolKeys } from "./symbol_keys.tsx";
import { Ticker } from "./ticker.tsx";
import { viewOnlyWords } from "./view_only.ts";

export function PhoneHeader(): JSX.Element {
  const isOpen = useSignal(false);
  const open = (): void => {
    isOpen.value = hello.value !== null;
  };
  // The key is there for the keyboard and for screen readers; a thumb may hit the line anywhere.
  return (
    <>
      <header class="header" onClick={open}>
        {market.value !== null && (
          <button type="button" class="symbol-key" aria-haspopup="dialog">
            {market.value.symbol}
          </button>
        )}
        <Ticker />
        <SimulationMark />
        <PhoneClock />
        <LinkLamp />
      </header>
      {isOpen.value && <Sheet onClose={() => (isOpen.value = false)} />}
    </>
  );
}

function Sheet({ onClose }: { readonly onClose: () => void }): JSX.Element {
  const id = useId();
  const { reason } = linkInfo.value;
  return (
    <Modal class="sheet" labelledBy={id} onClose={onClose}>
      <h2 id={id} tabIndex={-1} autofocus>
        {titleOf(market.value)}
      </h2>
      <SymbolKeys onPick={onClose} />
      <LevelSwitches />
      <HoursChoice />
      <BarCountChoice />
      <LinkLamp />
      {reason !== "" && <p class="sheet-reason">{reason}</p>}
      <RollNote onPick={onClose} />
      {hello.value?.canTrade === false && <p class="sheet-view-only">{viewOnlyWords(hello.value.address).join(" ")}</p>}
      <button type="button" class="plain-key" onClick={onClose}>
        Done
      </button>
    </Modal>
  );
}

function titleOf(shown: typeof market.value): string {
  return shown === null ? "Symbol" : `${shown.instrument.name}, ${shown.contract.name}`;
}
