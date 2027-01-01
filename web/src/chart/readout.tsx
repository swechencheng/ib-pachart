/** The line at the top left: which chart this is, and the bar under the pointer or else the newest one. */

import { computed, type ReadonlySignal, type Signal, signal } from "@preact/signals";
import type { MouseEventParams } from "lightweight-charts";
import { type JSX, render } from "preact";
import { indexAt } from "../data/bars.ts";
import type { Bar } from "../data/types.ts";
import type { ChartCore } from "./core.ts";
import { everyFrame } from "./pace.ts";

const PRICES = [
  ["O", "open"],
  ["H", "high"],
  ["L", "low"],
  ["C", "close"],
] as const;

export interface ReadoutOptions {
  readonly name: ReadonlySignal<string>;
  readonly textOf: (ticks: number) => string;
  /** The number of the bar that starts at this time; null when it has none. */
  readonly numberOf: (time: number) => number | null;
  /** Whether the bars have their numbers below them. */
  readonly isCounted: Signal<boolean>;
  /** Little room: the prices are there only while a finger holds the crosshair. */
  readonly isPhone: boolean;
}

/** Shows the readout until the result is called. */
export function showReadout(
  root: HTMLElement,
  { chart, bars }: Pick<ChartCore, "chart" | "bars">,
  options: ReadoutOptions,
): () => void {
  const shown = signal<Bar | null>(null);
  let isPointing = false;
  /** The start of the bar under the crosshair; null right of the newest one. */
  let pointed: number | null = null;

  const update = (): void => {
    shown.value = options.isPhone && !isPointing ? null : barAt(bars.bars, pointed);
  };
  // The texts change where they are, at most once per frame. The rest of the page does not notice.
  const { ask, cancel } = everyFrame(update, () => {});
  const onCrosshair = ({ point, time }: MouseEventParams): void => {
    isPointing = point !== undefined;
    pointed = time === undefined ? null : Number(time);
    ask();
  };
  chart.subscribeCrosshairMove(onCrosshair);
  const unsubscribe = bars.subscribe({ onReset: ask, onBars: ask });
  update();

  const place = document.createElement("div");
  place.className = "readout";
  place.dataset["phone"] = String(options.isPhone);
  root.append(place);
  render(<Readout {...options} bar={shown} />, place);
  return () => {
    chart.unsubscribeCrosshairMove(onCrosshair);
    unsubscribe();
    cancel();
    render(null, place);
    place.remove();
  };
}

/** The bar that starts at this time, else the newest one. */
function barAt(bars: readonly Bar[], time: number | null): Bar | null {
  const bar = time === null ? undefined : bars[indexAt(bars, time)];
  return (bar?.time === time ? bar : bars.at(-1)) ?? null;
}

/** It is rendered only once: signals fill in the texts. */
function Readout({ name, textOf, numberOf, isCounted, isPhone, bar }: ReadoutOptions & { readonly bar: ReadonlySignal<Bar | null> }): JSX.Element {
  const textFrom = (read: (bar: Bar) => string): ReadonlySignal<string> => computed(() => (bar.value === null ? "" : read(bar.value)));
  const isEmpty = computed(() => bar.value === null);
  return (
    <>
      <strong>{name}</strong>
      <dl hidden={isEmpty}>
        {!isPhone && (
          <div class="bar-number">
            <dt>{textFrom(({ time }) => (numberOf(time) === null ? "" : "Bar"))}</dt>
            <dd>{textFrom(({ time }) => String(numberOf(time) ?? ""))}</dd>
          </div>
        )}
        {PRICES.map(([letter, part]) => (
          <div key={letter}>
            <dt>{letter}</dt>
            <dd>{textFrom((shown) => textOf(shown[part]))}</dd>
          </div>
        ))}
      </dl>
      {!isPhone && <Legend isCounted={isCounted} />}
    </>
  );
}

/**
 * The names of the averages, and the switch of the bar count. The header has no room for it: its end belongs to the warnings.
 * It has no line on the chart that would show its state, so it says in words when it is off.
 */
function Legend({ isCounted }: Pick<ReadoutOptions, "isCounted">): JSX.Element {
  const off = computed(() => (isCounted.value ? "" : " off"));
  return (
    <div class="averages">
      <span data-frame="5m">EMA 20</span>
      <span data-frame="15m">15m</span>
      <span data-frame="1h">1h</span>
      <button type="button" class="level" aria-pressed={isCounted} onClick={() => (isCounted.value = !isCounted.peek())}>
        Bar count<span aria-hidden="true">{off}</span>
      </button>
    </div>
  );
}
