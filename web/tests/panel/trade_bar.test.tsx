// @vitest-environment happy-dom
import { describe, expect, test, vi } from "vitest";
import { TradingPanel } from "../../src/panel/panel.tsx";
import { TradeBar } from "../../src/panel/trade_bar.tsx";
import type { Alert, Armed, Side, Trade } from "../../src/protocol.ts";
import { hello, isPanelOpen, isPanelShown, lastPrice, layout, trade } from "../../src/state.ts";
import { answerQuestion, EMPTY_TRADE, MES, positionOf, RULE } from "../fake_page.ts";
import { group, leg, longTrade, openGroup, tradeOf } from "../orders/build.ts";
import { openStage, type Stage, tap } from "./stage.ts";

/** Longer than the page waits before it takes a press for a new one. */
const A_WHILE_MS = 500;

const open = (value: Trade = EMPTY_TRADE): Stage => openStage(<TradeBar />, () => (trade.value = value));
/** What stands between the account and the key, line by line. */
const lines = (page: Stage): readonly (string | null)[] => page.all(".standing > *").map((line) => line.textContent);

describe("the key", () => {
  test("opens the panel and, in the same place, puts it away", async () => {
    const page = open();
    const key = page.key("Trade");

    tap(key);
    expect(isPanelOpen.value).toBe(true);
    expect(key.textContent).toBe("Hide");

    await page.pass(A_WHILE_MS);
    tap(key);
    expect(isPanelOpen.value).toBe(false);
    expect(key.textContent).toBe("Trade");
  });

  test("does not close again with the second of two quick taps what the first one has opened", () => {
    const page = open();

    tap(page.key("Trade"));
    tap(page.key("Hide"));

    expect(isPanelOpen.value).toBe(true);
  });
});

test("it says whose money is at stake and leads to the other account", () => {
  const page = open();

  tap(page.key("Paper account"));

  expect(answerQuestion(false)).toBe("Trade the real account?");
  expect(page.server.calls).toEqual([]);
  page.frame(() => (trade.value = { ...EMPTY_TRADE, account: "real" }));
  expect(page.key("Real account")).toBeDefined();
});

describe("the position", () => {
  test("is told with what it brings, and follows the market", () => {
    const page = open(longTrade());
    expect(lines(page)).toEqual(["Long 2 at 6908.25+$17.50"]);
    expect(page.get(".standing .position-result").className).toBe("position-result gain");

    page.frame(() => (lastPrice.value = 27630));

    expect(lines(page)).toEqual(["Long 2 at 6908.25\u2212$7.50"]);
  });

  test("is told when there is none", () => {
    expect(lines(open())).toEqual(["No position"]);
  });

  test("is not denied before the server has told what is open", () => {
    const page = openStage(<TradeBar />, () => (trade.value = null));
    expect(lines(page)).toEqual([]);

    page.frame(() => (trade.value = EMPTY_TRADE));
    expect(lines(page)).toEqual(["No position"]);
  });

  test.each<[string, Partial<Trade>]>([
    ["in the contract before the roll", { positions: [{ ...positionOf(2), contractId: 10, contract: "MESZ6" }] }],
    ["in another symbol", { positions: [{ ...positionOf(1), symbol: "NQ", contractId: 41 }] }],
    ["that only the account knows", { alerts: [{ kind: "mismatch", subject: "MES", level: "warn", text: "the account holds 1 more", orderIds: [], missing: null }] }],
  ])("one %s is not denied either while the open panel tells of it", (_, values) => {
    const page = open({ ...EMPTY_TRADE, ...values });

    tap(page.key("Trade"));

    expect(lines(page)).toEqual([]);
  });

  test("two trades against each other do not look like none", () => {
    const short = group("b", [leg(3, "stop", 27655, { side: 1, quantity: 2 })], { side: -1, quantity: 2, open: 2 });

    expect(lines(open(tradeOf([openGroup(), short], { positions: [] })))).toEqual(["Long 2, short 2"]);
  });
});

describe("the note below it", () => {
  const alert = (level: Alert["level"], text: string): Alert => ({ kind: "roll", subject: "MES", level, text, orderIds: [], missing: null });
  const inNQ = { ...positionOf(1), symbol: "NQ", contractId: 41 };
  const other = (isBad: boolean): Trade["other"] => ({ account: "real", text: "MES +1, 2 orders", isBad });
  const armed = (side: Side, quantity: number, symbol = "MES"): Armed => ({ id: `${symbol}${side}`, symbol, side, quantity, bar: 3300, rule: RULE, reverse: false });
  const everything = { alerts: [alert("warn", "the roll waits"), alert("bad", "long 1 without a stop")], positions: [inNQ], other: other(true) };

  test.each<[string, Partial<Trade>, string, string | null]>([
    ["a trade in danger", everything, "Long 1 without a stop", "bad"],
    ["then one in the other account", { ...everything, alerts: [alert("warn", "the roll waits")] }, "Real account: MES +1, 2 orders", "bad"],
    ["then what has to be decided here", { ...everything, alerts: [alert("warn", "the roll waits")], other: other(false) }, "The roll waits", "warn"],
    ["then an entry that goes out by itself, and that the chart does not show yet", { armed: [armed(1, 1), armed(-1, 1, "NQ")], other: other(false) }, "Armed to buy 1 when the bar closes", null],
    ["or two of them", { armed: [armed(1, 1), armed(-1, 2)] }, "Armed to buy 1, sell 2 when the bar closes", null],
    ["then a trade in another symbol", { positions: [inNQ], other: other(false) }, "NQ long 1", null],
    ["then the other account", { other: other(false) }, "Real account: MES +1, 2 orders", null],
  ])("tells the worst: %s", (_, values, words, level) => {
    const page = openStage(<TradeBar />, () => {
      trade.value = { ...EMPTY_TRADE, ...values };
      if (hello.value !== null) hello.value = { ...hello.value, instruments: [MES, { ...MES, symbol: "NQ" }] };
    });

    const note = page.get(".standing-note");
    expect(note.textContent).toBe(words);
    expect(note.dataset["level"] ?? null).toBe(level);
    expect(note.getAttribute("role")).toBe(level === null ? null : "alert");
  });

  test("a connection that stays away counts before all of them: what is known of the orders is old then", async () => {
    const page = open(longTrade({ alerts: [alert("bad", "long 1 without a stop")] }));

    page.frame(() => (trade.value = longTrade({ link: "down", alerts: [alert("bad", "long 1 without a stop")] })));
    await page.pass(2900);
    expect(page.text(".standing-note")).toBe("Long 1 without a stop");

    await page.pass(200);
    expect(page.text(".standing-note")).toBe("Orders are not connected.");
    expect(page.get(".standing-note").dataset["level"]).toBe("bad");

    page.frame(() => (trade.value = longTrade()));
    expect(page.all(".standing-note")).toEqual([]);
  });

  test("without a connection nobody knows that there is no position", async () => {
    const page = open({ ...EMPTY_TRADE, link: "down" });
    await page.pass(3100);
    expect(lines(page)).toEqual(["Orders are not connected."]);

    tap(page.key("Trade")); // the panel says it at its top
    expect(lines(page)).toEqual([]);
  });

  test("takes the place of the words that there is no position", () => {
    expect(lines(open({ ...EMPTY_TRADE, other: other(true) }))).toEqual(["Real account: MES +1, 2 orders"]);
    expect(lines(open(longTrade({ other: other(true) })))).toHaveLength(2);
  });

  test("leaves to the open panel what stands there anyway", () => {
    const page = open({ ...EMPTY_TRADE, ...everything, other: other(false) });

    tap(page.key("Trade"));

    expect(lines(page)).toEqual(["Real account: MES +1, 2 orders"]);
  });
});

describe("a tap on what it says", () => {
  const phone = (): Stage =>
    openStage(<Phone />, () => {
      layout.value = "phone";
      trade.value = longTrade();
    });
  const Phone = () => (
    <>
      {isPanelShown.value && <TradingPanel />}
      <TradeBar />
    </>
  );
  const tapWords = (page: Stage): void => page.get(".standing").click();
  /** The card lies 260 pixels below the upper edge of what can be scrolled. */
  function layOut(): void {
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function measure(this: Element) {
      return new DOMRect(0, this.matches(".position") ? 560 : 300, 100, 40);
    });
  }

  test("opens the panel at the position, and brings it back into sight when it is open", async () => {
    layOut();
    const page = phone();

    tapWords(page);
    await page.pass(50);
    expect(isPanelOpen.value).toBe(true);
    expect(page.get(".panel-body").scrollTop).toBe(260);

    page.get(".panel-body").scrollTop = 0;
    tapWords(page);
    await page.pass(50);
    expect(isPanelOpen.value).toBe(true);
    expect(page.get(".panel-body").scrollTop).toBe(260);
  });

  test("opens the panel at its beginning when nothing is open", async () => {
    layOut();
    const page = phone();
    page.frame(() => (trade.value = EMPTY_TRADE));

    tapWords(page);
    await page.pass(50);

    expect(page.get(".panel-body").scrollTop).toBe(0);
  });
});
