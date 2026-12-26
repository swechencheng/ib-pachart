/** The line above the charts of a wide screen: what is shown, and whether it can be trusted. */

import type { JSX } from "preact";
import { hello } from "../state.ts";
import { AccountKey, OtherAccount, SimulationMark } from "./account.tsx";
import { PhoneClock } from "./countdown.tsx";
import { LinkLamp } from "./link_lamp.tsx";
import { RollNote } from "./roll_note.tsx";
import { Short } from "./short.tsx";
import { HoursChoice, LevelSwitches } from "./switches.tsx";
import { SymbolKeys } from "./symbol_keys.tsx";
import { Ticker } from "./ticker.tsx";

export function Header(): JSX.Element {
  const isKnown = hello.value !== null;
  const isViewOnly = hello.value?.canTrade === false;
  return (
    <header class="header">
      {isKnown && (
        <>
          <SymbolKeys />
          <Ticker />
          <LevelSwitches />
          <HoursChoice />
        </>
      )}
      {/* From the right to the left: what comes last is left out first when there is too little room. */}
      <div class="header-end">
        <AccountKey />
        <SimulationMark />
        <LinkLamp />
        {isViewOnly && <PhoneClock />}
        <OtherAccount />
        <RollNote />
        {isViewOnly && <ViewOnly />}
      </div>
    </header>
  );
}

function ViewOnly(): JSX.Element {
  const hint = (where: string): string =>
    `View only. To trade ${where} add ${hello.value?.address} to server.trading_clients.`;
  return (
    <span class="note view-only" title={hint("from this address")}>
      <Short text={hint("from this address")} rest={hint("here")} />
    </span>
  );
}
