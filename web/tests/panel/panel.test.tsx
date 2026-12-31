// @vitest-environment happy-dom
import { expect, onTestFinished, test, vi } from "vitest";
import { TradingPanel } from "../../src/panel/panel.tsx";
import { isReversing } from "../../src/settings.ts";
import { ask, hello, lastPrice, layout, market, pad, preview, trade } from "../../src/state.ts";
import { CONTRACT, EMPTY_TRADE, MES, openPage, positionOf } from "../fake_page.ts";
import { longTrade, openGroup } from "../orders/build.ts";
import { react, show } from "../ui/render.ts";
import { click, keyIn, openStage, pointAt } from "./stage.ts";

test("the pad, why nothing can be sent, and the ticket", () => {
  const stage = openStage(<TradingPanel />);

  expect(stage.all(".panel-body > *").map((part) => part.className)).toEqual(["pad", "panel-reason", "ticket"]);
});

test("below them everything that comes and goes, and the day in its own place at the lower edge", () => {
  const older = { ...openGroup("old", 91), contractId: 10 };
  const stage = openStage(<TradingPanel />, () => {
    trade.value = longTrade({
      groups: [openGroup(), older],
      positions: [positionOf(2), { ...positionOf(2), contractId: 10, contract: "MESZ6" }, { ...positionOf(-1), symbol: "ES", contractId: 31 }],
      alerts: [{ kind: "mismatch", subject: "MES", level: "warn", text: "the account holds something else", orderIds: [], missing: null }],
    });
    if (hello.value !== null) hello.value = { ...hello.value, instruments: [MES, { ...MES, symbol: "ES" }] };
  });

  expect(stage.all(".panel-body > *").map((part) => part.className)).toEqual(["pad", "panel-reason", "ticket", "position", "orders", "older"]);
  expect(stage.all(".panel-foot > *").map((part) => part.className)).toEqual(["alerts", "elsewhere", "day"]);
});

test("a phone has no height to spare: the day scrolls with the rest, the lower edge belongs to what has to be answered", () => {
  const stage = openStage(<TradingPanel />, () => (layout.value = "phone"));

  expect(stage.all(".panel-body > *").map((part) => part.className)).toEqual(["pad", "panel-reason", "ticket", "day"]);
  expect(stage.get(".panel-foot").childNodes).toHaveLength(0);

  const alerts = [{ kind: "roll", subject: "MES", level: "warn", text: "the roll waits", orderIds: [], missing: null } as const];
  stage.frame(() => (trade.value = longTrade({ alerts })));

  expect(stage.all(".panel-body > *").map((part) => part.className)).toEqual(["pad", "panel-reason", "ticket", "position", "orders", "day"]);
  expect(stage.all(".panel-foot > *").map((part) => part.className)).toEqual(["alerts"]);
});

test("the reason has its place also when there is none, and it is told to those who do not see it", () => {
  const stage = openStage(<TradingPanel />);
  expect(stage.text(".panel-reason")).toBe("");
  expect(stage.get(".panel-reason").getAttribute("role")).toBe("status");

  stage.frame(() => (trade.value = { ...EMPTY_TRADE, link: "down" }));
  expect(stage.text(".panel-reason")).toBe("Orders are not connected.");

  stage.frame(() => (trade.value = { ...EMPTY_TRADE, day: { ...EMPTY_TRADE.day, blocked: "3 losing trades today, no more entries" } }));
  expect(stage.text(".panel-reason")).toBe("No more entries today.");
  expect(stage.text(".alert > p")).toBe("3 losing trades today, no more entries");
});

test("the panel shows what is there from its first moment, follows with every frame, and leaves nothing behind", () => {
  vi.useFakeTimers();
  onTestFinished(() => void vi.useRealTimers());
  openPage();
  const page = show(<TradingPanel />);
  expect(keyIn(page.root, "Buy").textContent).toBe("Buy6910.25");

  react(() => (ask.value = 27644));
  expect(keyIn(page.root, "Buy").textContent).toBe("Buy6910.25");
  react(() => void vi.advanceTimersToNextFrame());
  expect(keyIn(page.root, "Buy").textContent).toBe("Buy6911.00");

  pointAt(keyIn(page.root, "Buy"));
  expect(preview.value?.entry).toBe(27644);
  page.remove();
  expect(preview.value).toBeNull();
  react(() => void vi.advanceTimersToNextFrame()); // the last one it had asked for
  expect(vi.getTimerCount()).toBe(0);
  react(() => (lastPrice.value = 27650));
  expect(vi.getTimerCount()).toBe(0);
});

test("a key that appears under the pointer does not take the press that was meant for what was there before", async () => {
  const stage = openStage(<TradingPanel />);

  stage.frame(() => (trade.value = longTrade()));
  await stage.pass(0);
  click(stage.key("Cancel Target 2"));
  expect(stage.server.commands).toEqual([]);

  await stage.pass(300);
  click(stage.key("Cancel Target 2"));
  expect(stage.server.commands).toHaveLength(1);
});

test("the switch that turns exits into reversals does not take such a press either", async () => {
  const stage = openStage(<TradingPanel />);

  stage.frame(() => (trade.value = longTrade()));
  await stage.pass(0);
  click(stage.key("Reverses"));
  expect(isReversing.value).toBe(false);

  await stage.pass(300);
  click(stage.key("Reverses"));
  expect(isReversing.value).toBe(true);
});

const inES = { symbol: "ES", contractId: 31, contract: "ESH7" };

test.each<[string, () => void]>([
  ["symbol", () => (market.value = { symbol: "ES", instrument: { ...MES, symbol: "ES" }, contract: { ...CONTRACT, id: 31 }, roll: null })],
  ["account", () => (trade.value = { ...longTrade(), account: "real" })],
])("the card of a position in another %s takes no press that was meant for the one before", async (_, change) => {
  const stage = openStage(<TradingPanel />, () => (trade.value = longTrade({ positions: [positionOf(2), { ...positionOf(-1), ...inES }] })));

  stage.frame(change);
  await stage.pass(0);
  click(stage.key("Close"));
  expect(stage.server.commands).toEqual([]);

  await stage.pass(300);
  click(stage.key("Close"));
  expect(stage.server.commands).toHaveLength(1);
});

test("without prices there is a panel too", () => {
  const stage = openStage(<TradingPanel />, () => {
    trade.value = null;
    pad.value = null;
    lastPrice.value = null;
  });

  expect(stage.text(".panel-reason")).toBe("Orders are not connected.");
  expect(stage.key("Buy stop").disabled).toBe(true);
});
