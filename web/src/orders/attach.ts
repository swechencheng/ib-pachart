/** Brings the orders, the position, drafts, the preview and the fills onto the five-minute chart. */

import { computed, effect } from "@preact/signals";
import { type ISeriesApi, LineSeries } from "lightweight-charts";
import type { PriceChart } from "../chart/api.ts";
import { priceText } from "../format.ts";
import { isPanelShown, lastPrice, market, trade } from "../state.ts";
import { moveChips } from "./chips.tsx";
import { createFillPainter } from "./fill_painter.ts";
import { fillMarks } from "./fills.ts";
import { createLayer } from "./layer.tsx";
import { placeChips, type Places } from "./layout.ts";
import { CHIP_MARGIN, chipHeight, READOUT_HEIGHT } from "./measures.ts";
import { createMemory } from "./memory.ts";
import { createPainter } from "./painter.ts";
import { createPointer, type Pointer } from "./pointer.ts";
import { isReady } from "./readiness.ts";
import type { Row } from "./rows.ts";
import { createScene } from "./scene.ts";

/** Has no data and shows nothing, only carries what is drawn here. The library skips a series that is not visible. */
const CARRIER = {
  lineVisible: false,
  pointMarkersVisible: false,
  crosshairMarkerVisible: false,
  lastValueVisible: false,
  priceLineVisible: false,
  autoscaleInfoProvider: () => null,
} as const;

/** Call the result before the chart is removed: it takes everything away again. */
export function attachOrders(chart: PriceChart, { isPhone }: { readonly isPhone: boolean }): () => void {
  const chipsAt = isPhone ? "left" : "right";
  const scene = createScene();
  const marks = computed(() => {
    const shown = market.value;
    return shown === null ? [] : fillMarks(trade.value?.fills ?? [], shown.contract.id, shown.instrument);
  });
  const fills = createFillPainter({ chart, marks: () => marks.peek() });
  const touch = matchMedia("(pointer: coarse)");
  /** What can only be looked at stays small. */
  const height = (): number => chipHeight(touch.matches && isPanelShown.peek());
  const memory = createMemory();
  const hadOther = (key: string, y: number): boolean => memory.hadOther(key, y, height());
  const pointer = createPointer({ chart, rows: scene.rows, fillAt: fills.at, hadOther });
  const layer = createLayer({ chart, chipsAt, rows: scene.rows, pointer });
  let places: Places = new Map();

  // The last series: what it carries lies above the drawings.
  const carrier = chart.chart.addSeries(LineSeries, CARRIER);
  carrier.attachPrimitive(fills.primitive);
  carrier.attachPrimitive(
    createPainter({
      chart,
      chipsAt,
      picture: () => ({ rows: scene.rows.peek(), tints: scene.tints.peek(), places, strong: pointer.strong.peek(), isPale: !isReady.peek() }),
      textOf: priceNow,
    }),
  );
  const stopPlacing = chart.onPaint(() => {
    pointer.refresh();
    const rows = scene.rows.peek();
    places = placeNow(chart, { rows, before: places, pointer, height: height() });
    memory.note(rows, places);
    moveChips(layer.element, places, { height: height(), ratio: devicePixelRatio, strong: pointer.strong.peek() });
    fit(layer.element, chart, height());
  });
  const repaint = repainterOf(carrier);
  const stopRepainting = effect(() => {
    for (const shown of [scene.rows, scene.tints, marks, pointer.strong, isReady, isPanelShown]) void shown.value;
    repaint();
  });
  touch.addEventListener("change", repaint);

  return () => {
    stopRepainting();
    stopPlacing();
    touch.removeEventListener("change", repaint);
    pointer.dispose();
    layer.dispose();
    scene.dispose();
    chart.chart.removeSeries(carrier);
  };
}

const priceNow = (ticks: number): string => {
  const grid = market.peek()?.instrument;
  return grid === undefined ? "" : priceText(ticks, grid);
};

interface Placing {
  readonly rows: readonly Row[];
  readonly before: Places;
  readonly pointer: Pointer;
  /** That of the chips. */
  readonly height: number;
}

function placeNow({ chart, yOf }: PriceChart, { rows, before, pointer, height }: Placing): Places {
  const last = lastPrice.peek();
  const pane = {
    top: READOUT_HEIGHT,
    height: chart.paneSize().height,
    chipHeight: height,
    lastY: last === null ? null : yOf(last),
    yOf,
    steady: pointer.strong.peek(),
  };
  return placeChips(rows, pane, before);
}

/** Tells the style sheet what only the chart knows. */
function fit({ style }: HTMLElement, { chart }: PriceChart, height: number): void {
  const sizes = { "--axis": chart.priceScale("right").width(), "--margin": CHIP_MARGIN, "--chip": height };
  for (const [name, size] of Object.entries(sizes)) {
    if (style.getPropertyValue(name) !== `${size}px`) style.setProperty(name, `${size}px`);
  }
}

/** Of all functions of the library that lead to a paint, a change of a price line does the least besides. */
function repainterOf(series: ISeriesApi<"Line">): () => void {
  const line = series.createPriceLine({ price: 0, lineVisible: false, axisLabelVisible: false });
  return () => line.applyOptions({});
}
