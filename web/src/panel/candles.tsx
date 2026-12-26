/** The last bar and the running one between the keys that act on them. Attributes are bound to signals: nothing is rendered with a price. */

import { computed, type ReadonlySignal } from "@preact/signals";
import type { JSX } from "preact";
import { priceText } from "../format.ts";
import { type CandleShape, shapesOf } from "./candle_shape.ts";
import { painted, type PadBars } from "./painted.ts";
import { shownInstrument } from "./shown_contract.ts";

const shapes = computed(() => shapesOf(painted.bars.value));

/** Each candle stands under the left part of its keys, its prices beside it. */
const CENTERS = { final: 40, running: 184 } as const;
const HALF_BODY = 17;
const LABEL_GAP = 24;

type Attribute = keyof CandleShape | "display" | "direction" | "highText" | "lowText";
type Attributes = Readonly<Record<Exclude<Attribute, "isUp">, ReadonlySignal<string>>>;

const CANDLES = { final: attributesOf("final"), running: attributesOf("running") };

export function Candles(): JSX.Element {
  return (
    <svg class="pad-bars" aria-hidden="true">
      <Candle which="final" />
      <Candle which="running" />
    </svg>
  );
}

function Candle({ which }: { readonly which: keyof PadBars }): JSX.Element {
  const { display, direction, high, low, bodyTop, bodyHeight, highLabel, lowLabel, highText, lowText } = CANDLES[which];
  const x = CENTERS[which];
  return (
    <g data-state={which} data-direction={direction} display={display}>
      <line x1={x} x2={x} y1={high} y2={low} />
      <rect x={x - HALF_BODY} width={2 * HALF_BODY} y={bodyTop} height={bodyHeight} />
      <text x={x + LABEL_GAP} y={highLabel} dy="0.35em">
        {highText}
      </text>
      <text x={x + LABEL_GAP} y={lowLabel} dy="0.35em">
        {lowText}
      </text>
    </g>
  );
}

function attributesOf(which: keyof PadBars): Attributes {
  const place = (read: (shape: CandleShape) => number): ReadonlySignal<string> =>
    computed(() => {
      const shape = shapes.value[which];
      return shape === null ? "0" : `${read(shape).toFixed(2)}%`;
    });
  const price = (end: "high" | "low"): ReadonlySignal<string> =>
    computed(() => {
      const [bar, instrument] = [painted.bars.value[which], shownInstrument.value];
      return bar === null || instrument === null ? "" : priceText(bar[end], instrument);
    });
  return {
    display: computed(() => (shapes.value[which] === null ? "none" : "inline")),
    direction: computed(() => (shapes.value[which]?.isUp === false ? "down" : "up")),
    high: place((shape) => shape.high),
    low: place((shape) => shape.low),
    bodyTop: place((shape) => shape.bodyTop),
    bodyHeight: place((shape) => shape.bodyHeight),
    highLabel: place((shape) => shape.highLabel),
    lowLabel: place((shape) => shape.lowLabel),
    highText: price("high"),
    lowText: price("low"),
  };
}
