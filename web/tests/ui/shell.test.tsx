// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { reportOnce } from "../../src/net/report.ts";
import type { Trade } from "../../src/protocol.ts";
import { askTrader, hello, isPanelOpen, layout, market, question, toasts, trade } from "../../src/state.ts";
import type { FiveMinuteChart, ShellParts } from "../../src/ui/parts.ts";
import { Shell } from "../../src/ui/shell.tsx";
import { EMPTY_TRADE, openPage } from "../fake_page.ts";
import { react, show, type Shown } from "./render.ts";

vi.mock("../../src/net/report.ts", () => ({ reportOnce: vi.fn<() => void>() }));

/** What the parts have done, in their order. */
let log: string[];
let paint: () => void;
let barCount: number;
let drawings: { arrive(): Promise<void>; fail(): Promise<void> };
let page: Shown;

beforeEach(() => {
  vi.useFakeTimers();
  openPage();
  log = [];
  barCount = 500;
  layout.value = "wide";
  question.value = null;
});

afterEach(() => {
  page.remove();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

function fakeChart(name: string, root: HTMLElement): FiveMinuteChart {
  const hooks = new Set<() => void>();
  paint = () => {
    for (const hook of hooks) hook();
  };
  const chart = {
    root,
    bars: {
      get bars() {
        return Array.from({ length: barCount });
      },
    },
    onPaint: (hook: () => void) => {
      hooks.add(hook);
      return () => hooks.delete(hook);
    },
    dispose: () => log.push(`- ${name}`),
  };
  return chart as unknown as FiveMinuteChart;
}

/** The parts of the page that others have built, as far as the shell can see them. */
function standIns(change: Partial<ShellParts> = {}): ShellParts {
  let arrived: (tools: { attachDrawings: () => () => void }) => void;
  let failed: (error: Error) => void;
  const loading = new Promise<{ attachDrawings: () => () => void }>((resolve, reject) => {
    [arrived, failed] = [resolve, reject];
  });
  const settle = async (): Promise<void> => void (await vi.advanceTimersByTimeAsync(0));
  const attachDrawings = () => {
    log.push("+ drawings");
    return () => void log.push("- drawings");
  };
  drawings = {
    arrive: () => (arrived({ attachDrawings }), settle()),
    fail: () => (failed(new Error("offline")), settle()),
  };
  return {
    createFiveMinuteChart(root, { isPhone }) {
      log.push(`+ 5m${isPhone ? " phone" : ""}`);
      root.append(document.createElement("canvas"));
      return fakeChart("5m", root);
    },
    createSideChart(_, frame) {
      log.push(`+ ${frame}`);
      return { dispose: () => void log.push(`- ${frame}`) };
    },
    attachOrders(_, { isPhone }) {
      log.push(`+ orders${isPhone ? " phone" : ""}`);
      return () => void log.push("- orders");
    },
    loadDrawings() {
      log.push("loading drawings");
      return loading;
    },
    TradingPanel: () => <p>The panel</p>,
    TradeBar: () => <p class="trade-bar">The bar</p>,
    ...change,
  };
}

const open = (change: Partial<ShellParts> = {}): void => {
  page = show(<Shell parts={standIns(change)} />);
};
const showLayout = (next: typeof layout.value): void => react(() => (layout.value = next));
/** Whether the chart keeps room for the drawing tools. */
const hasRoomForTools = (): boolean => page.get('[data-frame="5m"]').dataset["tools"] === "true";
const allowTrading = (isAllowed: boolean): void =>
  react(() => {
    if (hello.value !== null) hello.value = { ...hello.value, canTrade: isAllowed };
    trade.value = isAllowed ? EMPTY_TRADE : null;
  });
/** The browser paints, and what was put off until then happens. */
const firstPaint = (): void => {
  paint();
  vi.advanceTimersByTime(100);
};
/** Everything the parts have done since the last call. */
const news = (): readonly string[] => log.splice(0);

// --- what is created where ---

test("nothing is built before the server has said who this page is", () => {
  hello.value = null;
  open();

  expect(news()).toEqual([]);
  expect(page.all(".link")).toHaveLength(1);
  expect(page.get(".charts").dataset["empty"]).toBe("true");
});

test("a server that does not answer: the page says so where the charts will be", () => {
  hello.value = null;
  market.value = null;
  open();

  react(() => void vi.advanceTimersByTime(1000));

  expect(page.text(".charts")).toContain("The page keeps trying.");
});

test("a wide screen: three charts, the orders and the panel with the clock", () => {
  open();

  expect(news()).toEqual(expect.arrayContaining(["+ 15m", "+ 1h", "+ 5m", "+ orders"]));
  expect(page.all(".chart").map((item) => item.dataset["frame"])).toEqual(["15m", "1h", "5m"]);
  expect(page.all(".panel .clock")).toHaveLength(1);
  expect(page.text(".panel")).toContain("The panel");
});

test("less wide: the side charts go, the five-minute chart and its layers stay as they are", () => {
  open();
  const canvas = page.get("canvas");
  news();

  showLayout("middle");

  expect([...news()].sort()).toEqual(["- 15m", "- 1h"]);
  expect(page.get("canvas")).toBe(canvas);
  expect(page.get(".charts").dataset["alone"]).toBe("true");
  expect(page.all(".panel")).toHaveLength(1);

  showLayout("wide");
  expect([...news()].sort()).toEqual(["+ 15m", "+ 1h"]);
});

test("a phone: one chart with the orders, no drawing tools, and the line that opens the panel", async () => {
  layout.value = "phone";
  open();
  firstPaint();
  await drawings.arrive();

  expect(news()).toEqual(["+ 5m phone", "+ orders phone"]);
  expect(hasRoomForTools()).toBe(false);
  expect(page.all(".panel")).toHaveLength(0);
  expect(page.all("header button")).toHaveLength(1);
  expect(page.all(".trade-bar")).toHaveLength(1);
});

test("the panel of a phone comes and goes with the trader, the chart stays, and there is one clock", () => {
  layout.value = "phone";
  open();
  news();

  react(() => (isPanelOpen.value = true));
  expect(page.text(".panel")).toBe("The panel");
  expect(page.all('[role="timer"]')).toHaveLength(1);

  react(() => (isPanelOpen.value = false));
  expect(page.all(".panel")).toHaveLength(0);
  expect(news()).toEqual([]);
});

test("on a phone the page goes back to its place when the keyboard goes, and stays while another field is chosen", () => {
  const scrollTo = vi.spyOn(window, "scrollTo").mockImplementation(() => undefined);
  isPanelOpen.value = true;
  layout.value = "phone";
  open({ TradingPanel: () => <><input class="one" /><input class="two" /></> });
  const [one, two] = [page.get<HTMLInputElement>(".one"), page.get<HTMLInputElement>(".two")];

  one.focus();
  two.focus();
  expect(scrollTo).not.toHaveBeenCalled();

  two.blur();
  expect(scrollTo.mock.calls).toEqual([[0, 0]]);
});

test("a phone that may only look on: one chart and nothing else", async () => {
  allowTrading(false);
  layout.value = "phone";
  open();
  firstPaint();
  await drawings.arrive();

  expect(news()).toEqual(["+ 5m phone"]);
  expect(page.all(".panel, .trade-bar")).toHaveLength(0);
  expect(page.all("header button")).toHaveLength(1);
});

test("from the desk to the phone: the layers go before the chart they lie on, then a new chart comes", () => {
  open();
  news();

  showLayout("phone");

  const seen = news();
  expect(seen.filter((entry) => !/15m|1h/.test(entry))).toEqual(["- orders", "- 5m", "+ 5m phone", "+ orders phone"]);
});

test("who may only look on gets neither panel nor orders nor drawings", async () => {
  allowTrading(false);
  open();
  firstPaint();
  await drawings.arrive();

  expect([...news()].sort()).toEqual(["+ 15m", "+ 1h", "+ 5m"]);
  expect(page.get(".shell").dataset["canTrade"]).toBe("false");
  expect(page.all(".panel")).toHaveLength(0);
  expect(hasRoomForTools()).toBe(false);
});

test("the right to trade can come and go with a restart of the server, the chart stays", () => {
  open();
  news();

  allowTrading(false);
  expect(news()).toEqual(["- orders"]);
  expect(page.all(".panel")).toHaveLength(0);

  allowTrading(true);
  expect(news()).toEqual(["+ orders"]);
  expect(page.all(".panel")).toHaveLength(1);
});

test("real money changes the look of the whole page", () => {
  open();
  expect(page.get(".shell").dataset["account"]).toBe("paper");

  const real: Trade = { ...EMPTY_TRADE, account: "real" };
  react(() => (trade.value = real));

  expect(page.get(".shell").dataset["account"]).toBe("real");
});

// --- the drawings come later ---

test("the drawing tools are loaded when the first bars are on the screen, and only once", async () => {
  barCount = 0;
  open();
  firstPaint();
  expect(news()).not.toContain("loading drawings");
  expect(hasRoomForTools()).toBe(true);

  barCount = 500;
  firstPaint();
  firstPaint();
  expect(news()).toEqual(["loading drawings"]);

  await drawings.arrive();
  expect(news()).toEqual(["+ drawings"]);
  expect(hasRoomForTools()).toBe(true);
});

test("drawings lie above the orders and go first", async () => {
  open();
  firstPaint();
  await drawings.arrive();
  news();

  page.remove();

  expect(news().filter((entry) => !/15m|1h/.test(entry))).toEqual(["- drawings", "- orders", "- 5m"]);
});

test("drawings that arrive after the chart has gone are not attached", async () => {
  open();
  firstPaint();
  showLayout("phone");
  news();

  await drawings.arrive();

  expect(news()).toEqual([]);
});

test("without the drawing tools everything else works, and the trader hears about it once", async () => {
  open();
  firstPaint();

  await drawings.fail();

  expect(toasts.value.map((toast) => [toast.level, toast.text])).toEqual([
    ["warn", "The drawing tools could not be loaded. Load the page again to get them."],
  ]);
  expect(reportOnce).toHaveBeenCalled();
  expect(hasRoomForTools()).toBe(false);
  expect(page.all(".panel")).toHaveLength(1);
});

// --- one part fails, the others go on ---

const broken = (): never => {
  throw new Error("broken");
};

test("a chart that cannot be drawn does not take the panel along", () => {
  open({ createFiveMinuteChart: broken });

  expect(page.text(".panel")).toContain("The panel");
  expect(toasts.value.map((toast) => toast.text)).toEqual(["The chart could not be drawn. Load the page again."]);
});

test("orders that cannot be shown on the chart are still in the panel", () => {
  open({ attachOrders: broken });

  expect(news()).toContain("+ 5m");
  expect(page.text(".panel")).toContain("The panel");
  expect(toasts.value.map((toast) => toast.text)).toEqual([
    "The orders cannot be shown on the chart. The panel lists them. Load the page again.",
  ]);
});

test("a panel that fails leaves charts and clock, and says what holds for the orders", () => {
  open({ TradingPanel: broken });

  expect(news()).toContain("+ 5m");
  expect(page.all(".panel .clock")).toHaveLength(1);
  expect(page.text('.panel [role="alert"]')).toBe(
    "The panel has stopped working. Your orders stay at the broker. Load the page again.",
  );
});

test("a question that cannot be shown leaves the page as it is, and the answer is not yes", async () => {
  open();
  const showModal = vi.spyOn(HTMLDialogElement.prototype, "showModal").mockImplementation(broken);
  const answered = vi.fn<(isYes: boolean) => void>();

  react(() => void askTrader({ title: "Reverse?", text: "Sells 2.", yes: "Reverse", isHeld: false }).then(answered));
  await vi.advanceTimersByTimeAsync(1000);

  expect(page.text('[role="alert"]')).toBe("A question could not be shown, so nothing was sent. Load the page again.");
  expect(page.text(".panel")).toContain("The panel");
  expect(news()).not.toContain("- 5m");
  expect(answered).not.toHaveBeenCalled();
  showModal.mockRestore();
});
