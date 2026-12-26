/** A scene on a fresh page, read as the trader reads the chart: by its rows and by the words on their keys. */

import type { ChipKey, Row } from "../../src/orders/rows.ts";
import { createScene, type Scene } from "../../src/orders/scene.ts";
import * as state from "../../src/state.ts";
import { type FakeServer, openPage } from "../fake_page.ts";

export interface View {
  readonly page: FakeServer;
  readonly scene: Scene;
  keys(): readonly string[];
  rowOf(key: string): Row;
  /** The key with these words on the chip of a row. */
  keyOf(row: string, text: string): ChipKey;
}

export function openView(): View {
  const page = openPage();
  state.status.value = null;
  state.preview.value = state.draftPrice.value = state.draftPair.value = null;
  const scene = createScene();
  const keys = (): readonly string[] => scene.rows.value.map((row) => row.key);
  const rowOf = (key: string): Row => {
    const row = scene.rows.value.find((item) => item.key === key);
    if (row === undefined) throw new Error(`no row ${key} among ${keys().join(", ")}`);
    return row;
  };
  return {
    page,
    scene,
    keys,
    rowOf,
    keyOf(row, text) {
      const found = rowOf(row).keys.find((key) => key.text === text);
      if (found === undefined) throw new Error(`no key ${text} on ${row}`);
      return found;
    },
  };
}

/** Once the server has answered. */
export const answered = (): Promise<void> => new Promise((resolve) => setTimeout(resolve));
