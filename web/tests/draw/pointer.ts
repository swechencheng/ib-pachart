/** A mouse and fingers for the tests. The fake chart stands at the corner of the window, so its pixels are the window's. */

import type { FakeChart } from "./fake_chart.ts";

type More = Partial<Pick<PointerEventInit, "shiftKey" | "altKey" | "metaKey" | "ctrlKey" | "button" | "pointerId">>;

const mouse = (type: string, x: number, y: number, buttons: number, more: More): PointerEvent =>
  new PointerEvent(type, {
    clientX: x,
    clientY: y,
    pointerId: 1,
    pointerType: "mouse",
    isPrimary: true,
    button: 0,
    buttons,
    bubbles: true,
    cancelable: true,
    ...more,
  });

export const press = (chart: FakeChart, x: number, y: number, more: More = {}): boolean =>
  chart.chart.chartElement().dispatchEvent(mouse("pointerdown", x, y, 1, more));

/** With the button down. */
export const drag = (chart: FakeChart, x: number, y: number, more: More = {}): boolean =>
  chart.chart.chartElement().dispatchEvent(mouse("pointermove", x, y, 1, more));

/** With no button down. */
export const hover = (chart: FakeChart, x: number, y: number, more: More = {}): boolean =>
  chart.chart.chartElement().dispatchEvent(mouse("pointermove", x, y, 0, more));

export const lift = (chart: FakeChart, x: number, y: number, more: More = {}): boolean =>
  chart.chart.chartElement().dispatchEvent(mouse("pointerup", x, y, 0, more));

export function click(chart: FakeChart, x: number, y: number, more: More = {}): void {
  hover(chart, x, y, more);
  press(chart, x, y, more);
  lift(chart, x, y, more);
}

/** `finger` 1 is the first one on the glass. */
export function touch(chart: FakeChart, type: "down" | "move" | "up" | "cancel", x: number, y: number, finger = 1): boolean {
  return chart.chart.chartElement().dispatchEvent(
    new PointerEvent(`pointer${type}`, {
      clientX: x,
      clientY: y,
      pointerId: 10 + finger,
      pointerType: "touch",
      isPrimary: finger === 1,
      button: type === "move" ? -1 : 0,
      buttons: type === "up" || type === "cancel" ? 0 : 1,
      bubbles: true,
      cancelable: true,
    }),
  );
}
