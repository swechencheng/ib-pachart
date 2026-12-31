// @vitest-environment happy-dom
/** One part of the page fails, the others go on. The parts inside of the shell are made to fail one after the other. */

import type { JSX } from "preact";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { reportOnce } from "../../src/net/report.ts";
import { layout, trade } from "../../src/state.ts";
import { Guard } from "../../src/ui/guard.tsx";
import type { FiveMinuteChart, ShellParts } from "../../src/ui/parts.ts";
import { Shell } from "../../src/ui/shell.tsx";
import { EMPTY_TRADE, openPage } from "../fake_page.ts";
import { react, show, type Shown } from "./render.ts";

const failing = vi.hoisted(() => ({ part: "" }));
/** Takes the place of a component that fails when the test wants it. */
const fragile = vi.hoisted(() => (name: string) => () => {
  if (failing.part === name) throw new Error(`${name} is broken`);
  return null;
});
vi.mock("../../src/net/report.ts", () => ({ reportOnce: vi.fn<() => void>() }));
vi.mock("../../src/ui/ticker.tsx", () => ({ Ticker: fragile("ticker") }));
vi.mock("../../src/ui/toasts.tsx", () => ({ Toasts: fragile("toasts") }));

let page: Shown;

const chart = { root: document.createElement("div"), bars: { bars: [] }, onPaint: () => () => {}, dispose() {} };
const parts: ShellParts = {
  createFiveMinuteChart: () => chart as unknown as FiveMinuteChart,
  createSideChart: () => ({ dispose() {} }),
  attachOrders: () => () => {},
  loadDrawings: () => new Promise(() => {}),
  TradingPanel: () => <p>The panel</p>,
  TradeBar: fragile("bar"),
};

beforeEach(() => {
  vi.mocked(reportOnce).mockClear();
  failing.part = "";
  openPage();
  layout.value = "wide";
});

afterEach(() => page.remove());

const Broken = (): JSX.Element => {
  throw new Error("broken");
};

test("what works is shown as it is", () => {
  page = show(
    <Guard words="It has stopped working.">
      <p>All is well</p>
    </Guard>,
  );

  expect(page.root.textContent).toBe("All is well");
});

test("what fails is replaced by a sentence and logged, its neighbours stay", () => {
  page = show(
    <>
      <Guard words="It has stopped working.">
        <Broken />
      </Guard>
      <p class="neighbour">All is well</p>
    </>,
  );

  expect(page.text('[role="alert"]')).toBe("It has stopped working.");
  expect(page.text(".neighbour")).toBe("All is well");
  expect(reportOnce).toHaveBeenCalledWith("It has stopped working.", expect.objectContaining({ message: "broken" }));
});

test.each(["wide", "phone"] as const)("on a %s screen the chart goes on without the line above it", (wanted) => {
  failing.part = "ticker";
  layout.value = wanted;

  page = show(<Shell parts={parts} />);

  expect(page.text(".shell > .failure")).toBe("The line above the chart has stopped working. Load the page again.");
  expect(page.all('[data-frame="5m"]')).toHaveLength(1);
});

test("a phone keeps its chart without the line that opens the panel, and says that it is gone", () => {
  failing.part = "bar";
  layout.value = "phone";

  page = show(<Shell parts={parts} />);

  expect(page.text(".shell > .failure")).toBe("The line below the chart has stopped working. Load the page again.");
  expect(page.all('[data-frame="5m"]')).toHaveLength(1);
});

test("the page goes on without its messages, and says that there will be none", () => {
  failing.part = "toasts";

  page = show(<Shell parts={parts} />);

  expect(page.text(".chart-notes")).toBe("The messages have stopped working. Load the page again.");
  expect(page.all(".panel")).toHaveLength(1);
});

test("real money is marked on the page also when the line above the chart has failed", () => {
  failing.part = "ticker";
  page = show(<Shell parts={parts} />);

  react(() => (trade.value = { ...EMPTY_TRADE, account: "real" }));

  expect(page.get(".shell").dataset["account"]).toBe("real");
});
