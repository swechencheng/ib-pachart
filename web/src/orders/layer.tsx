/** Everything of the orders that is an element above the chart: the chips, the plus, and what a fill has to say. */

import { effect, type ReadonlySignal } from "@preact/signals";
import { type JSX, render } from "preact";
import type { PriceChart } from "../chart/api.ts";
import { priceText } from "../format.ts";
import { isPanelShown, market } from "../state.ts";
import { Chips } from "./chips.tsx";
import { choosePrice } from "./drafts.ts";
import type { PlacedMark } from "./fill_painter.ts";
import type { ChipsAt } from "./measures.ts";
import type { Pointer } from "./pointer.ts";
import { isInReach, isReady } from "./readiness.ts";
import type { Row } from "./rows.ts";

export interface Layer {
  readonly element: HTMLElement;
  dispose(): void;
}

interface LayerOptions {
  readonly chart: PriceChart;
  readonly chipsAt: ChipsAt;
  readonly rows: ReadonlySignal<readonly Row[]>;
  readonly pointer: Pick<Pointer, "plusY" | "mark">;
}

export function createLayer({ chart, chipsAt, rows, pointer }: LayerOptions): Layer {
  const element = document.createElement("div");
  element.className = "order-layer";
  element.dataset["chips"] = chipsAt;
  chart.root.append(element);
  render(
    <>
      <Chips rows={rows} />
      <Plus y={pointer.plusY} chart={chart} />
      <FillHint mark={pointer.mark} />
    </>,
    element,
  );
  const stopMarking = effect(() => {
    element.dataset["pale"] = String(!isReady.value);
    element.dataset["through"] = String(!isInReach.value);
    element.dataset["keys"] = String(isPanelShown.value);
  });
  const handOn = (event: WheelEvent): void => {
    const isUsed = !chart.chart.chartElement().dispatchEvent(new WheelEvent("wheel", event));
    if (isUsed) event.preventDefault();
  };
  element.addEventListener("wheel", handOn, { passive: false });
  return {
    element,
    dispose() {
      stopMarking();
      render(null, element);
      element.remove();
    },
  };
}

interface PlusProps {
  readonly y: ReadonlySignal<number | null>;
  readonly chart: PriceChart;
}

/** The mouse goes through it, or the crosshair below would vanish: `pointer.ts` knows when a press means the plus. */
function Plus({ y, chart }: PlusProps): JSX.Element | null {
  const price = y.value === null ? null : chart.ticksAt(y.value);
  const grid = market.value?.instrument;
  if (price === null || grid === undefined) return null;
  return (
    <button
      type="button"
      class="order-plus"
      tabIndex={-1}
      aria-label={`Choose ${priceText(price, grid)} for an order`}
      style={{ "--y": `${y.value}px` }}
      onClick={() => choosePrice(price)}
    />
  );
}

function FillHint({ mark }: { readonly mark: ReadonlySignal<PlacedMark | null> }): JSX.Element | null {
  if (mark.value === null) return null;
  const { x, y, mark: fill } = mark.value;
  return (
    <div class="order-hint" role="tooltip" data-side={fill.side === 1 ? "buy" : "sell"} style={{ "--x": `${x}px`, "--y": `${y}px` }}>
      {fill.texts.map((text) => (
        <div key={text}>{text}</div>
      ))}
    </div>
  );
}
