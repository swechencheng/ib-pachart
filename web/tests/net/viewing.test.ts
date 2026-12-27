// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { live } from "../../src/data/live.ts";
import { wantedSymbol } from "../../src/net/line.ts";
import { reportOnce } from "../../src/net/report.ts";
import { chosenRule, watchedSymbol } from "../../src/settings.ts";
import * as state from "../../src/state.ts";
import { CONTRACT } from "../fake_page.ts";
import { type OpenSession, openSession } from "./open_session.ts";
import * as says from "./server_says.ts";

vi.mock("../../src/net/report.ts", () => ({ reportOnce: vi.fn<() => void>() }));

const NQ = { symbol: "NQ", contract: { ...CONTRACT, id: 22, name: "NQH7" } };
let page: OpenSession;

beforeEach(() => {
  vi.useFakeTimers();
  vi.mocked(reportOnce).mockClear();
  page = openSession();
  page.greet();
});

afterEach(() => {
  page.session.stop();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

const reconnect = (): void => {
  page.sockets.last.break();
  vi.advanceTimersByTime(250);
};

/** Lets time pass on a connection that stays alive. */
const wait = (ms: number): void => {
  for (let passed = 0; passed < ms; passed += 5000) {
    page.say(says.status());
    vi.advanceTimersByTime(Math.min(5000, ms - passed));
  }
};

// --- live messages ---

test("a live message changes only what it names", () => {
  const signal = { now: null, close: null, nearest: 4 };
  page.say(says.live(2, { quote: [27_600, null], signal }));
  expect([state.bid.value, state.ask.value, state.pad.value, state.lastPrice.value]).toEqual([27_600, null, signal, 27_610]);

  page.say(says.live(3, { bars: says.running(27_605) }));
  expect([state.bid.value, state.ask.value, state.pad.value, state.lastPrice.value]).toEqual([27_600, null, signal, 27_605]);

  page.say(says.live(4, { signal: null }));
  expect(state.pad.value).toBeNull();
});

test("a correction of an old bar is not the last price", () => {
  page.say(says.live(2, { bars: [[says.NOW_MS / 1000 - 300, 27_600, 27_605, 27_590, 27_592]] }));

  expect(state.lastPrice.value).toBe(27_610);
  expect(live.store.bars.at(-2)?.close).toBe(27_592);
});

// --- a gap ---

test("a gap: the page asks for a snapshot once and takes nothing until it is there", () => {
  page.say(says.live(2, { quote: [1, 2] }));

  page.say(says.live(4, { quote: [3, 4] }), says.live(5, { quote: [5, 6] }), says.live(7, { quote: [7, 8] }));

  expect(state.bid.value).toBe(1);
  expect(page.heard("watch").map((message) => message.fresh)).toEqual([true, true]);
  page.say(says.snap(8), says.live(9, { quote: [9, 10] }));
  expect(state.bid.value).toBe(9);
  expect(page.heard("watch")).toHaveLength(2);
});

test("what an old connection still wanted to ask is not asked on the new one", () => {
  page.say(says.live(3), says.snap(4), says.live(6));
  reconnect();

  page.greet();
  vi.advanceTimersByTime(3000);

  expect(page.heard("watch")).toHaveLength(1);
});

test("a server that always leaves gaps is not asked more than once a second", () => {
  let seq = 1;

  for (let count = 0; count < 100; count += 1) {
    page.say(says.live((seq += 2)), says.snap((seq += 1)));
    vi.advanceTimersByTime(50);
  }

  expect(page.heard("watch").length).toBeLessThanOrEqual(7);
});

test("while a snapshot is missing for longer than a moment the page does not call itself live", () => {
  page.say(says.live(3));
  vi.advanceTimersByTime(900);
  expect(state.connection.value).toBe("live");

  vi.advanceTimersByTime(200);
  expect(state.connection.value).toBe("lost");

  page.say(says.snap(4));
  expect(state.connection.value).toBe("live");
});

test("a damaged snapshot: what is on the screen is old from then on, and the page asks for another one", () => {
  const damaged = { t: [1, 1], o: [1], h: [1], l: [1], c: [1] };

  page.say(says.snap(2, { bars: damaged }), says.live(3, { bars: says.running(27_620), quote: [1, 2] }));

  expect([state.lastPrice.value, state.bid.value]).toEqual([27_610, 27_610]);
  expect(page.heard("watch").map((message) => message.fresh)).toEqual([true, true]);
  expect(reportOnce).toHaveBeenCalledOnce();
  vi.advanceTimersByTime(1100);
  expect(state.connection.value).toBe("lost");
  page.say(says.snap(4), says.live(5, { quote: [3, 4] }));
  expect(state.connection.value).toBe("live");
  expect(state.bid.value).toBe(3);
});

test("snapshots that stay damaged are asked for once a second, not in a storm", () => {
  let seq = 1;

  for (let count = 0; count < 100; count += 1) {
    page.say(says.snap((seq += 1), { bars: { t: [1, 1], o: [1], h: [1], l: [1], c: [1] } }));
    vi.advanceTimersByTime(50);
  }

  expect(page.heard("watch").length).toBeLessThanOrEqual(7);
});

// --- another symbol ---

test("another symbol: the old one stays until the new snapshot is there", () => {
  const resets: boolean[] = [];
  const stop = live.store.subscribe({ onReset: (keepView) => resets.push(keepView), onBars: () => undefined });

  page.session.watch("NQ");
  expect(page.heard("watch").at(-1)).toMatchObject({ symbol: "NQ", fresh: false });
  page.say(says.live(2, { quote: [1, 2] }));
  expect(state.market.value?.symbol).toBe("MES");
  expect(state.bid.value).toBe(27_610);

  page.say(says.snap(3, NQ));
  expect(state.market.value).toMatchObject({ symbol: "NQ", instrument: { family: "NQ" }, contract: { name: "NQH7" } });
  expect(resets).toEqual([false]);
  stop();
});

test("a snapshot of a symbol that is no longer wanted is not shown, but counted", () => {
  page.session.watch("NQ");
  page.session.watch("MES");

  page.say(says.snap(2, NQ));
  expect(state.market.value?.symbol).toBe("MES");
  page.say(says.snap(3), says.live(4, { quote: [5, 6] }));

  expect(state.bid.value).toBe(5);
  expect(page.heard("watch").map((message) => message.symbol)).toEqual(["MES", "NQ", "MES"]);
});

test("the symbol on the charts is not asked for again", () => {
  page.session.watch("MES");

  expect(page.heard("watch")).toHaveLength(1);
});

test("a symbol chosen while the connection is gone is asked for when it is back", () => {
  page.sockets.last.break();
  page.session.watch("NQ");
  vi.advanceTimersByTime(250);
  page.sockets.last.accept();

  page.say(says.hello());

  expect(page.heard("watch")).toMatchObject([{ symbol: "NQ", fresh: true }]);
});

test("a remembered symbol the server does not offer any more gives way to the default", () => {
  watchedSymbol.value = "ZB";

  reconnect();
  page.greet();

  expect(wantedSymbol.value).toBe("MES");
  expect(page.heard("watch")).toMatchObject([{ symbol: "MES" }]);
});

test("a symbol without a chart yet: the page waits, and what it shows is not live", () => {
  page.session.watch("NQ");
  wait(1100);

  expect(state.connection.value).toBe("lost");
  expect(state.market.value?.symbol).toBe("MES");
  wait(20_000);
  expect(page.heard("watch")).toHaveLength(2);

  page.say(says.snap(2, NQ));
  expect(state.connection.value).toBe("live");
});

test("changing one's mind again and again does not hide that the chart is getting old", () => {
  for (const symbol of ["NQ", "MES", "NQ"]) {
    page.session.watch(symbol);
    vi.advanceTimersByTime(400);
  }

  expect(state.connection.value).toBe("lost");
});

test("a price that was being set up belongs to its contract", () => {
  state.draftPrice.value = 27_500;
  state.draftPair.value = { upper: 27_700, lower: 27_500 };
  page.say(says.snap(2));
  expect(state.draftPrice.value).toBe(27_500);

  page.say(says.snap(3, { contract: { ...CONTRACT, id: 12, name: "MESM7" } }));

  expect(state.draftPrice.value).toBeNull();
  expect(state.draftPair.value).toBeNull();
});

// --- the exit rule ---

test("the exit rule of the server is told back when it differs from what the page assumed", () => {
  vi.advanceTimersByTime(200);

  const symbols = { MES: { maxChaseTicks: 4, rule: { mode: "bar", ticks: 20, r: 1 } } } as const;
  page.say(says.trade({ limits: { ...says.trade().limits, symbols } }));

  expect(page.heard("watch").at(-1)).toEqual({
    t: "watch",
    symbol: "MES",
    rule: { mode: "bar", ticks: 20, r: 1 },
    fresh: false,
  });
});

test("after a refresh with another index on the charts its rule is told as soon as the server has said it", () => {
  page.session.stop();
  page = openSession();
  watchedSymbol.value = "NQ";
  page.greet();
  vi.advanceTimersByTime(1000);

  const [first, ...more] = page.heard("watch").filter((message) => !message.fresh);
  expect([first?.symbol, first?.rule, more]).toEqual(["NQ", { mode: "swing", ticks: 80, r: 2 }, []]);
});

test("another symbol: the server hears the rule of its index together with it, and only once", () => {
  vi.advanceTimersByTime(200);

  page.session.watch("NQ");
  page.say(says.snap(2, NQ));
  vi.advanceTimersByTime(1000);

  const rule = { mode: "swing", ticks: 80, r: 2 };
  expect(page.heard("watch").slice(1)).toEqual([{ t: "watch", symbol: "NQ", rule, fresh: false }]);
});

test("while the trader changes his rule the server hears of it at most every 150 ms, and always the last one", () => {
  vi.advanceTimersByTime(200);
  const before = page.heard("watch").length;

  for (let ticks = 1; ticks <= 20; ticks += 1) {
    chosenRule.value = { mode: "ticks", ticks: { ES: ticks }, r: 2 };
    vi.advanceTimersByTime(30);
  }
  vi.advanceTimersByTime(1000);

  const told = page.heard("watch").slice(before);
  expect(told.length).toBeLessThanOrEqual(6);
  expect(told.at(0)?.rule.ticks).toBe(1);
  expect(told.at(-1)?.rule.ticks).toBe(20);
  expect(told.every((message) => !message.fresh)).toBe(true);
});

test("a trade message without a new rule is no reason to ask again", () => {
  for (let count = 0; count < 20; count += 1) {
    page.say(says.trade());
    vi.advanceTimersByTime(100);
  }

  expect(page.heard("watch")).toHaveLength(1);
});
