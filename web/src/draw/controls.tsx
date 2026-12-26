/** Everything of the drawings that is an element above the chart: the tools, the bar at the selected drawings, the field for a text. */

import { render } from "preact";
import type { PriceChart } from "../chart/api.ts";
import type { Book } from "./book.ts";
import type { Commands } from "./commands.ts";
import type { DrawingLayer } from "./layer.ts";
import { LookBar } from "./look_bar.tsx";
import { TextField } from "./text_field.tsx";
import { ToolBar } from "./toolbar.tsx";

export interface ControlsOptions {
  readonly layer: DrawingLayer;
  readonly book: Book;
  readonly commands: Commands;
}

/** Call the result before the layer goes: a text that is being written is handed over then. */
export function showControls(chart: PriceChart, { layer, book, commands }: ControlsOptions): () => void {
  const element = document.createElement("div");
  element.className = "drawing-layer";
  chart.root.append(element);
  // Scrolling and zooming go on when a bar comes under the pointer, and the page itself never zooms.
  const handOn = (event: WheelEvent): void => {
    const isUsed = !chart.chart.chartElement().dispatchEvent(new WheelEvent("wheel", event));
    if (isUsed) event.preventDefault();
  };
  element.addEventListener("wheel", handOn, { passive: false });
  render(
    <>
      <ToolBar book={book} commands={commands} />
      <LookBar chart={chart} layer={layer} book={book} commands={commands} />
      <TextField chart={chart} layer={layer} />
    </>,
    element,
  );
  return () => {
    render(null, element);
    element.remove();
  };
}
