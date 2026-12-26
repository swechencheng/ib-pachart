/** The time until the running five-minute bar closes, large in the panel and small on the phone. */

import { computed } from "@preact/signals";
import type { JSX } from "preact";
import { live } from "../data/live.ts";
import { clockText, timeText } from "../format.ts";
import { market, status } from "../state.ts";
import { type ClockFace, clockFace, leftInMinute } from "./bar_clock.ts";
import { serverSecond } from "./second.ts";

/** The blocks from left to right; the last one empties first. */
const MINUTES = [0, 1, 2, 3, 4];
const NOTHING_KNOWN = "–:––";

const weekday = new Intl.DateTimeFormat("en", { weekday: "short" });

const face = computed<ClockFace | null>(() => {
  const symbol = market.value?.symbol;
  const hours = symbol === undefined ? undefined : status.value?.markets[symbol];
  return clockFace(serverSecond.value, hours, live.sessions.value);
});

export function Countdown(): JSX.Element {
  const shown = face.value;
  const left = shown === null || shown.phase === "closed" ? 0 : shown.left;
  return (
    <section class="clock" data-phase={shown?.phase ?? "unknown"}>
      <div class="clock-digits" {...timerOf(shown)}>
        {digitsOf(shown)}
      </div>
      <div class="clock-words">{shown !== null && <Words {...shown} />}</div>
      <div class="clock-minutes" aria-hidden="true">
        {MINUTES.map((minute) => {
          const block = leftInMinute(left, minute);
          return <i key={minute} data-moving={block.isMoving} style={{ "--left": block.left }} />;
        })}
      </div>
    </section>
  );
}

export function PhoneClock(): JSX.Element {
  const shown = face.value;
  return (
    <div class="phone-clock" data-phase={shown?.phase ?? "unknown"} {...timerOf(shown)}>
      {digitsOf(shown)}
    </div>
  );
}

function Words({ phase, bar, moment }: ClockFace): JSX.Element {
  if (phase === "closed") {
    return (
      <>
        <b>Market closed</b>opens {weekday.format(moment * 1000)} {timeText(moment)}
      </>
    );
  }
  return (
    <>
      {bar !== null && <b>Bar {bar}</b>}closes {timeText(moment)}
    </>
  );
}

function digitsOf(shown: ClockFace | null): string {
  return shown === null ? NOTHING_KNOWN : clockText(shown.left);
}

function timerOf(shown: ClockFace | null): { role: "timer"; "aria-label": string } {
  const event = shown?.phase === "closed" ? "the market opens" : "the bar closes";
  return { role: "timer", "aria-label": `Time until ${event}` };
}
