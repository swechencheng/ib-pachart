/** What the charts show besides the candles. The switches of the levels look like their lines, so they are the legend too. */

import type { JSX } from "preact";
import type { LevelName } from "../data/levels.ts";
import type { Hours } from "../data/sessions.ts";
import { hours, isBarCountShown, shownLevels } from "../settings.ts";
import { Short } from "./short.tsx";

interface Switch {
  readonly name: LevelName;
  readonly text: string;
  readonly label: string;
  readonly line: "solid" | "dashed" | "dotted";
}

const YESTERDAY: readonly Switch[] = [
  { name: "yesterdayHigh", text: "High", label: "Yesterday's high", line: "solid" },
  { name: "yesterdayLow", text: "Low", label: "Yesterday's low", line: "solid" },
  { name: "yesterdayClose", text: "Close", label: "Yesterday's close", line: "dashed" },
];
const TODAY: readonly Switch[] = [
  { name: "todayHigh", text: "High", label: "Today's high", line: "solid" },
  { name: "todayLow", text: "Low", label: "Today's low", line: "solid" },
  { name: "todayOpen", text: "Open", label: "Today's open", line: "dotted" },
];

export function LevelSwitches(): JSX.Element {
  return (
    <div class="levels">
      <DayGroup day="yesterday" title="Yesterday" switches={YESTERDAY} />
      <DayGroup day="today" title="Today" switches={TODAY} />
    </div>
  );
}

interface DayProps {
  readonly day: "yesterday" | "today";
  readonly title: string;
  readonly switches: readonly Switch[];
}

function DayGroup({ day, title, switches }: DayProps): JSX.Element {
  return (
    <div class="level-group" role="group" aria-label={title} data-day={day}>
      <span class="level-day">
        <Short text={title} rest={title.slice(0, 1)} />
      </span>
      {switches.map((item) => (
        <LevelSwitch key={item.name} {...item} />
      ))}
    </div>
  );
}

function LevelSwitch({ name, text, label, line }: Switch): JSX.Element {
  const isShown = shownLevels.value[name];
  const toggle = (): void => {
    shownLevels.value = { ...shownLevels.value, [name]: !isShown };
  };
  return (
    <button type="button" class="level" data-line={line} aria-label={label} title={label} aria-pressed={isShown} onClick={toggle}>
      <Short text={text} rest={text.slice(0, 1)} />
    </button>
  );
}

const HOURS: readonly { readonly value: Hours; readonly label: string; readonly rest: string }[] = [
  { value: "all", label: "All hours", rest: "All" },
  { value: "regular", label: "Regular hours", rest: "RTH" },
];

export function HoursChoice(): JSX.Element {
  return (
    <div class="choice" role="group" aria-label="Hours on the charts">
      {HOURS.map(({ value, label, rest }) => (
        <button
          key={value}
          type="button"
          aria-label={label}
          title={label}
          aria-pressed={hours.value === value}
          onClick={() => (hours.value = value)}
        >
          <Short text={label} rest={rest} />
        </button>
      ))}
    </div>
  );
}

/**
 * On the sheet of the phone; a wide screen has it in the legend of the chart. Two keys, because a single one looks like an
 * offer to show the numbers, and who takes it would switch them off.
 */
export function BarCountChoice(): JSX.Element {
  return (
    <div class="sheet-row">
      <span>Bar count</span>
      <div class="choice" role="group" aria-label="Bar count">
        {[true, false].map((isOn) => (
          <button key={String(isOn)} type="button" aria-pressed={isBarCountShown.value === isOn} onClick={() => (isBarCountShown.value = isOn)}>
            {isOn ? "On" : "Off"}
          </button>
        ))}
      </div>
    </div>
  );
}
