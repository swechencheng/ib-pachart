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

/** Says what to do about it, or just the fact where there is no room for that; the style sheet chooses. */
function ViewOnly(): JSX.Element {
  const first = `View only. To trade here add ${hello.value?.address}`;
  const second = "to server.trading_clients in config/app.json.";
  return (
    <span class="note view-only" title={`${first} ${second}`}>
      <span class="view-only-hint">
        {first} <br />
        {second}
      </span>
      <span class="view-only-mark">View only</span>
    </span>
  );
}
