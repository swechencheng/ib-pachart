/** The orders of a long trade as chips on the fake chart, and a mouse: for the tests of what the pointer does there. */

import { render } from "preact";
import { listenToKeys } from "../../src/keys.ts";
import { Chips } from "../../src/orders/chips.tsx";
import type { PlacedMark } from "../../src/orders/fill_painter.ts";
import { createPointer, type Pointer } from "../../src/orders/pointer.ts";
import type { Row } from "../../src/orders/rows.ts";
import { createScene } from "../../src/orders/scene.ts";
import { isPriceTicketOpen } from "../../src/settings.ts";
import * as state from "../../src/state.ts";
import { openPage } from "../fake_page.ts";
import { longTrade } from "./build.ts";
import { createFakeChart, type FakeChart } from "./fake_chart.ts";
import { createHand, type Hand } from "./hand.ts";

/** Of the long trade on the fake chart the target lies at y = 116, the average at 268, and the stop here. */
export const STOP = 344;
/** The height of a tick. */
export const TICK = 4;

export interface Stage {
  readonly chart: FakeChart;
  readonly mouse: Hand;
  readonly pointer: Pointer;
  /** The element with the chips. */
  readonly layer: HTMLElement;
  rowOf(key: string): Row | undefined;
  chipOf(key: string): HTMLElement;
  /** The fill that is found wherever the pointer looks for one. */
  putMark(mark: PlacedMark | null): void;
  /** How many presses have reached the library below. */
  presses(): number;
  /** What the server was told, once it has answered: the price of a move, the name of any other command. */
  sent(): Promise<readonly unknown[]>;
  close(): void;
}

export function openStage(): Stage {
  const page = openPage();
  state.status.value = null;
  state.draftPrice.value = state.draftPair.value = state.activeTool.value = null;
  isPriceTicketOpen.value = false;
  state.trade.value = longTrade();
  const [chart, scene, layer] = [createFakeChart(), createScene(), document.createElement("div")];
  chart.root.append(layer);
  render(<Chips rows={scene.rows} />, layer);
  let [mark, presses]: [PlacedMark | null, number] = [null, 0];
  const pointer = createPointer({ chart, rows: scene.rows, fillAt: () => mark, hadOther: () => false });
  chart.element.addEventListener("pointerdown", () => void (presses += 1), { capture: true });
  const stopKeys = listenToKeys(window);
  return {
    chart,
    mouse: createHand(),
    pointer,
    layer,
    rowOf: (key) => scene.rows.value.find((row) => row.key === key),
    chipOf(key) {
      const chip = layer.querySelector<HTMLElement>(`[data-row="${key}"]`);
      if (chip === null) throw new Error(`no chip ${key}`);
      return chip;
    },
    putMark(put) {
      mark = put;
    },
    presses: () => presses,
    async sent() {
      await new Promise((resolve) => setTimeout(resolve));
      return page.commands.map((command) => (command.c === "move" ? command.price : command.c));
    },
    close() {
      pointer.dispose();
      scene.dispose();
      stopKeys();
      render(null, layer);
      document.body.replaceChildren();
    },
  };
}
