/** A mouse click on a drawing selects it, on a line or in its area. A press that the library keeps is none of ours. */

import type { PriceChart } from "../chart/api.ts";
import type { Surface } from "./manager.ts";

const MAIN_BUTTON = 0;
/** A press that moves farther scrolls the chart and is no click, in pixels. */
const MAX_TREMBLE = 4;

export function selectByClick(chart: PriceChart, { manager, heldBy, drawingAt }: Surface): () => void {
  const element = chart.chart.chartElement();
  let press = new AbortController();

  const select = ({ clientX, clientY, metaKey, ctrlKey }: PointerEvent): void => {
    const { left, top } = element.getBoundingClientRect();
    const id = drawingAt({ x: clientX - left, y: clientY - top });
    if (id !== null) manager.select(metaKey || ctrlKey ? toggled(manager.selection(), id) : [id]);
  };
  // It runs after the library, which has listened to the same element for longer.
  const onPress = ({ pointerType, button, clientX, clientY }: PointerEvent): void => {
    press.abort();
    if (pointerType !== "mouse" || button !== MAIN_BUTTON || heldBy() !== null) return;
    press = new AbortController();
    const { signal } = press;
    const onMove = (event: PointerEvent): void => {
      if (Math.hypot(event.clientX - clientX, event.clientY - clientY) > MAX_TREMBLE) press.abort();
    };
    window.addEventListener("pointermove", onMove, { signal });
    window.addEventListener("pointerup", select, { signal, once: true });
  };
  element.addEventListener("pointerdown", onPress, { capture: true });
  return () => {
    press.abort();
    element.removeEventListener("pointerdown", onPress, { capture: true });
  };
}

const toggled = (ids: readonly string[], id: string): readonly string[] =>
  ids.includes(id) ? ids.filter((other) => other !== id) : [...ids, id];
