// @vitest-environment happy-dom
import { expect, test } from "vitest";
import { live } from "../../src/data/live.ts";
import { SessionIndex } from "../../src/data/sessions.ts";
import { timeText } from "../../src/format.ts";
import { DayLine } from "../../src/panel/day.tsx";
import type { Day, Fill } from "../../src/protocol.ts";
import { hello, trade } from "../../src/state.ts";
import { EMPTY_TRADE, MES } from "../fake_page.ts";
import { fill } from "../orders/build.ts";
import { openStage, type Stage } from "./stage.ts";

const NQ = { ...MES, symbol: "NQ", tickValue: 5, family: "NQ" };

const open = (day: Partial<Day>, fills: readonly Fill[] = []): Stage =>
  openStage(<DayLine />, () => {
    trade.value = { ...EMPTY_TRADE, day: { ...EMPTY_TRADE.day, ...day }, fills };
    live.sessions.value = new SessionIndex([
      ["2027-01-04", 0, 1000, 100, 900],
      ["2027-01-05", 2000, 9000, 2100, 8000],
    ]);
    if (hello.value !== null) hello.value = { ...hello.value, instruments: [MES, NQ] };
  });
const rows = (stage: Stage): readonly (string | null)[][] => stage.all(".fill-row").map((row) => [...row.children].map((cell) => cell.textContent));

test.each<[Partial<Day>, string, string]>([
  [{}, "Today, no trades yet", "$0.00"],
  [{ trades: 1, realized: 23.75 }, "Today, 1 trade", "+$23.75"],
  [{ trades: 1, losers: 1, realized: -12.5 }, "Today, 1 trade, 1 lost", "−$12.50"],
  [{ trades: 3, losers: 1, realized: 42.1 }, "Today, 3 trades, 1 lost", "+$42.10"],
])("the day with %o is told as: %s", (day, words, result) => {
  const stage = open(day);

  expect(stage.text(".day-line > button")).toBe(words);
  expect(stage.text(".day-result")).toBe(result);
});

test("with a first trade still open the day is not without trades, and half of it may be closed already", () => {
  const stage = open({ realized: -1.24, commission: 1.24 }, [fill("a", 1, 27633, { time: 3010, quantity: 2 })]);
  expect(stage.text(".day-line")).toBe("Today, no trade finished yet−$1.24");

  stage.frame(() => {
    const fills = [...(trade.value?.fills ?? []), fill("b", -1, 27673, { time: 3020, role: "exit" })];
    trade.value = { ...EMPTY_TRADE, day: { ...EMPTY_TRADE.day, realized: 48.14, commission: 1.86 }, fills };
  });
  expect(stage.text(".day-line")).toBe("Today, no trade finished yet+$48.14");
});

test("the day tells when the trader has lifted its limits, right above its line", () => {
  const stage = open({ trades: 2, losers: 2, realized: -60 });
  expect(stage.all(".day-note")).toHaveLength(0);

  stage.frame(() => (trade.value = { ...EMPTY_TRADE, day: { ...EMPTY_TRADE.day, isLifted: true } }));

  expect(stage.text(".day-note")).toBe("You have lifted today's limits.");
  expect(stage.get(".day-note").nextElementSibling?.className).toBe("day-line");
});

test("a gain and a loss have their colours, and the commission is told", () => {
  const stage = open({ trades: 1, realized: 23.75, commission: 1.24 });
  expect(stage.get(".day-result").className).toBe("day-result gain");
  expect(stage.get(".day-result").title).toBe("After $1.24 of commission");

  stage.frame(() => (trade.value = { ...EMPTY_TRADE, day: { ...EMPTY_TRADE.day, realized: -1 } }));
  expect(stage.get(".day-result").className).toBe("day-result loss");

  stage.frame(() => (trade.value = EMPTY_TRADE));
  expect(stage.get(".day-result").className).toBe("day-result");
});

test("the fills of the day fold out, the newest first, each symbol with its own prices", () => {
  const stage = open({ trades: 1 }, [
    fill("yesterday", 1, 27000, { time: 500 }),
    fill("first", 1, 27000, { time: 2000 }),
    fill("a", 1, 27633, { time: 3010, quantity: 2 }),
    fill("b", -1, 100_000, { time: 3400, symbol: "NQ", role: "stop" }),
    fill("c", -1, 27671, { time: 4000, role: "target" }),
    fill("tomorrow", 1, 27000, { time: 9000 }),
  ]);
  expect(rows(stage)).toEqual([]);

  stage.frame(() => stage.key("Today, 1 trade").click());

  expect(stage.key("Today, 1 trade").getAttribute("aria-expanded")).toBe("true");
  expect(rows(stage)).toEqual([
    [timeText(4000), "Sold 1 MES", "6917.75", "target"],
    [timeText(3400), "Sold 1 NQ", "25000.00", "stop"],
    [timeText(3010), "Bought 2 MES", "6908.25", "entry"],
    [timeText(2000), "Bought 1 MES", "6750.00", "entry"],
  ]);
});

test("a day whose hours are not known shows all fills there are, and a day without any says so", () => {
  const stage = open({ date: "2027-02-01" }, [fill("a", 1, 27633, { role: "exit", symbol: "XX" })]);
  stage.frame(() => stage.key("Today, no trade finished yet").click());
  expect(rows(stage)).toEqual([[timeText(3010), "Bought 1 XX", "–", "close"]]);

  stage.frame(() => (trade.value = EMPTY_TRADE));
  expect(stage.text(".fills")).toBe("Nothing has been filled today.");
});

test("a page without the desk has no day", () => {
  expect(openStage(<DayLine />, () => (trade.value = null)).root.childElementCount).toBe(0);
});
