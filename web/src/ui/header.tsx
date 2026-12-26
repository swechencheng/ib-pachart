/** The line above the charts of a wide screen: what is shown, and whether it can be trusted. */

import type { JSX } from "preact";
import { hello } from "../state.ts";
import { AccountKey, OtherAccount, SimulationMark } from "./account.tsx";
import { PhoneClock } from "./countdown.tsx";
import { LinkLamp } from "./link_lamp.tsx";
import { RollNote } from "./roll_note.tsx";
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
      <div class="header-end">
        {isViewOnly && <ViewOnly />}
        <RollNote />
        <OtherAccount />
        {isViewOnly && <PhoneClock />}
        <LinkLamp />
        <SimulationMark />
        <AccountKey />
      </div>
    </header>
  );
}

function ViewOnly(): JSX.Element {
  const text = `View only. To trade from this address add ${hello.value?.address} to server.trading_clients.`;
  return (
    <span class="note" title={text}>
      {text}
    </span>
  );
}
