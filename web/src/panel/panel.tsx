/** Everything of the trading panel below the clock. */

import type { JSX } from "preact";
import { useLayoutEffect, useMemo, useRef } from "preact/hooks";
import { layout } from "../state.ts";
import { Alerts } from "./alerts.tsx";
import { DayLine } from "./day.tsx";
import { Elsewhere } from "./elsewhere.tsx";
import { isReasonMinor, reason } from "./faces.ts";
import { OlderContract } from "./older.tsx";
import { Orders } from "./orders.tsx";
import { SignalPad } from "./pad.tsx";
import { paintWithFrames } from "./painted.ts";
import { followPointer } from "./pointing.ts";
import { PositionCard } from "./position.tsx";
import { watchPlaces } from "./steady.ts";
import { Ticket } from "./ticket.tsx";

/**
 * Nothing in here that can be clicked moves by itself: the pad and the ticket have fixed heights, and whatever comes and
 * goes does so below them. The lower edge does not scroll; on a phone it is there only for what has to be answered.
 */
export function TradingPanel(): JSX.Element {
  const isPhone = layout.value === "phone";
  const root = useRef<HTMLDivElement>(null);
  const stopFrames = useMemo(paintWithFrames, []); // before the first rendering, which shows the painted copies
  useLayoutEffect(() => {
    const stops = [stopFrames, followPointer(), root.current === null ? () => {} : watchPlaces(root.current)];
    return () => {
      for (const stop of stops) stop();
    };
  }, []);
  return (
    <div class="panel-parts" ref={root}>
      <div class="panel-body">
        <SignalPad />
        <p class="panel-reason" role="status" data-minor={isReasonMinor}>
          {reason}
        </p>
        <Ticket />
        <PositionCard />
        <Orders />
        <OlderContract />
        {isPhone && <DayLine />}
      </div>
      <footer class="panel-foot">
        <Alerts />
        <Elsewhere />
        {!isPhone && <DayLine />}
      </footer>
    </div>
  );
}
