// @vitest-environment happy-dom
import { effect, type ReadonlySignal } from "@preact/signals";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { live } from "../../src/data/live.ts";
import { connectServer } from "../../src/net/api.ts";
import * as line from "../../src/net/line.ts";
import { PROTOCOL_VERSION } from "../../src/protocol.ts";
import * as state from "../../src/state.ts";
import { cancelLine } from "../../src/trade/actions.ts";
import { CONTRACT, positionOf } from "../fake_page.ts";
import { group, lineOf } from "../orders/build.ts";
import { type OpenSession, openSession } from "./open_session.ts";
import * as says from "./server_says.ts";

let page: OpenSession;

const texts = (): readonly string[] => state.toasts.value.map((toast) => toast.text);

beforeEach(() => {
  vi.useFakeTimers();
  page = openSession();
});

afterEach(() => {
  page.session.stop();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

// --- opening ---

test("after the greeting the page asks for the time and for its symbol", () => {
  page.sockets.last.accept();
  expect(page.sockets.last.sent).toEqual([]);

  page.say(says.hello());

  expect(state.hello.value?.address).toBe("127.0.0.1");
  expect(line.isGreeted.value).toBe(true);
  expect(page.heard("ping")).toHaveLength(1);
  expect(page.heard("watch")).toEqual([
    { t: "watch", symbol: "MES", rule: { mode: "swing", ticks: 20, r: 2 }, fresh: true },
  ]);
  expect(state.connection.value).toBe("opening");
});

test("the snapshot fills the page in one step, the bar in progress included", () => {
  const seen: (readonly unknown[])[] = [];
  const stop = effect(() => {
    seen.push([state.connection.value, state.market.value?.symbol, state.lastPrice.value, state.bid.value, state.ask.value]);
  });

  page.greet();

  expect(seen).toEqual([
    ["opening", undefined, null, null, null],
    ["live", "MES", 27_610, 27_610, 27_611],
  ]);
  expect(live.store.bars.at(-1)).toEqual({ time: says.NOW_MS / 1000, open: 27_600, high: 27_611, low: 27_599, close: 27_610 });
  expect(live.sessions.value.all).toHaveLength(1);
  expect(state.status.value?.feed).toBe("ready");
  expect(state.trade.value?.account).toBe("paper");
  stop();
});

test("a page that may only look has no desk, also when it could trade before", () => {
  page.greet();
  page.sockets.last.break();
  vi.advanceTimersByTime(250);
  page.sockets.last.accept();

  page.say(says.hello({ canTrade: false }));

  expect(state.canTrade.value).toBe(false);
  expect(state.trade.value).toBeNull();
});

// --- the time ---

test("the clock of the server counts, whatever the device believes", () => {
  page.sockets.last.accept();
  page.say(says.hello({ nowMs: says.NOW_MS }));
  expect(page.session.nowMs()).toBe(says.NOW_MS);

  vi.advanceTimersByTime(40);
  page.say({ t: "pong", echoMs: page.heard("ping")[0]?.echoMs ?? 0, nowMs: says.NOW_MS + 520 });

  expect(page.session.nowMs()).toBe(says.NOW_MS + 540);
});

test("pings go on every five seconds and end with the connection", () => {
  page.greet();
  vi.advanceTimersByTime(5000);
  page.say(says.status());
  vi.advanceTimersByTime(5000);
  expect(page.heard("ping")).toHaveLength(3);
  const old = page.sockets.last;

  old.break();
  vi.advanceTimersByTime(60_000);

  expect(old.sent.filter((text) => text.includes("ping"))).toHaveLength(3);
});

test("a message from the future means that the device has slept: the page asks for the time at once", () => {
  page.greet();

  page.say(says.live(2, { nowMs: page.nowMs() + 60_000 }));

  expect(page.heard("ping")).toHaveLength(2);
});

// --- losing the connection ---

test("without a connection the old state stays, but is not called live", () => {
  page.greet();

  page.sockets.last.break();

  expect(state.connection.value).toBe("lost");
  expect(line.isGreeted.value).toBe(false);
  expect(state.lastPrice.value).toBe(27_610);
  expect(live.store.bars).toHaveLength(3);
});

test("a page that was never live is still opening after a failed attempt", () => {
  page.sockets.last.break();

  expect(state.connection.value).toBe("opening");
});

test("a refresh of the connection in mid-bar keeps the view and goes on with the bar", () => {
  page.greet();
  const resets: boolean[] = [];
  const stop = live.store.subscribe({ onReset: (keepView) => resets.push(keepView), onBars: () => undefined });
  page.sockets.last.break();
  vi.advanceTimersByTime(250);

  page.greet();
  page.say(says.live(2, { bars: says.running(27_630) }));

  expect(resets).toEqual([true]);
  expect(state.connection.value).toBe("live");
  expect(state.lastPrice.value).toBe(27_630);
  expect(live.store.bars).toHaveLength(3);
  stop();
});

test("the page remembers until when it was up to date", () => {
  page.greet();
  vi.advanceTimersByTime(4000);
  page.say(says.live(2, { quote: [1, 2], nowMs: page.nowMs() }));
  const lastPrice = page.nowMs();
  vi.advanceTimersByTime(3000);
  page.say(says.status());
  const lastWord = page.nowMs();

  page.sockets.last.break();
  vi.advanceTimersByTime(250);
  page.sockets.last.accept();
  page.say(says.hello({ nowMs: page.nowMs() }));

  expect(line.lastPriceMs.value).toBe(lastPrice);
  expect(line.lastHeardMs.value).toBe(lastWord);
});

test.each([
  ["is silent", { markets: { MES: { isOpen: true, until: 0, isStale: true } } }],
  ["is closed", { markets: { MES: { isOpen: false, until: 0, isStale: false } } }],
  ["has lost its gateway", { feed: "down" }],
] as const)("the snapshot of a market that %s does not tell how old the last price is", (_, trouble) => {
  page.sockets.last.accept();

  page.say(says.hello(), says.status(trouble), says.snap(1));

  expect(line.lastPriceMs.value).toBeNull();
});

test("a page that comes back while the gateway is gone remembers its last price, but not for another symbol", () => {
  page.greet();
  const lastPrice = page.nowMs();
  page.sockets.last.break();
  vi.advanceTimersByTime(250);
  page.sockets.last.accept();

  page.say(says.hello({ nowMs: page.nowMs() }), says.status({ feed: "down" }), says.snap(1, { nowMs: page.nowMs() }));
  expect(line.lastPriceMs.value).toBe(lastPrice);

  const markets = { NQ: { isOpen: true, until: 0, isStale: false } };
  page.session.watch("NQ");
  page.say(says.status({ feed: "down", markets }), says.snap(2, { symbol: "NQ", contract: { ...CONTRACT, id: 21 }, nowMs: page.nowMs() }));
  expect(line.lastPriceMs.value).toBeNull();
});

// --- commands ---

test("a command carries the account and the time of the server", async () => {
  page.greet();
  page.say(says.trade({ account: "real" }));

  const answer = page.session.command({ c: "flatten", symbol: "MES" });

  const [sent] = page.heard("cmd");
  expect(sent).toMatchObject({ account: "real", atMs: page.nowMs(), cmd: { c: "flatten", symbol: "MES" } });
  page.say({ t: "ack", id: sent?.id ?? "", ok: true, code: "", text: "" });
  await expect(answer).resolves.toMatchObject({ ok: true });
});

test("a question about an order of one account is not answered for the other one", async () => {
  const leg = { orderId: 7, role: "stop", side: -1, type: "STP", price: 27_600, quantity: 1, filled: 0 } as const;
  connectServer(page.session);
  page.greet();
  const agreed = cancelLine(lineOf([group("a", [{ ...leg, asked: null, status: "working", note: "" }])], "stop"));
  const asked = state.question.value;

  page.say(says.trade({ account: "real" }));
  asked?.answer(true); // too late: the key that says yes has gone with the dialog
  await vi.advanceTimersByTimeAsync(0);

  expect(asked?.title).toBe("Remove the stop?");
  expect(page.heard("cmd")).toEqual([]);
  expect(state.question.value).toBeNull();
  expect(texts()).toEqual(["The server is on the real account now. Nothing was sent."]);
  await expect(agreed).resolves.toBe(false);
});

test("switching the account and rolling are answered as well", async () => {
  page.greet();

  const switched = page.session.switchAccount("real", true);
  const rolled = page.session.rollNow("MES");

  const [account] = page.heard("account");
  const [roll] = page.heard("roll");
  expect(account).toMatchObject({ to: "real", isConfirmed: true, atMs: page.nowMs() });
  expect(roll).toMatchObject({ symbol: "MES", atMs: page.nowMs() });
  page.say({ t: "ack", id: roll?.id ?? "", ok: false, code: "not_possible", text: "a position is open" });
  page.say({ t: "ack", id: account?.id ?? "", ok: true, code: "", text: "" });
  await expect(switched).resolves.toMatchObject({ ok: true });
  await expect(rolled).resolves.toMatchObject({ ok: false, text: "a position is open" });
});

test("a command in flight when the connection breaks has an unknown outcome and is not sent again", async () => {
  page.greet();
  const answer = page.session.command({ c: "flatten", symbol: "MES" });

  page.sockets.last.break();
  vi.advanceTimersByTime(250);
  page.greet();

  await expect(answer).resolves.toMatchObject({ ok: false, code: "unknown_outcome" });
  expect(page.heard("cmd")).toEqual([]);
});

test("a refusal that comes after the page has given up waiting still tells that nothing was done", async () => {
  page.greet();
  const answers = [page.session.command({ c: "flatten", symbol: "MES" }), page.session.command({ c: "breakEven", symbol: "MES" })];
  await vi.advanceTimersByTimeAsync(8000);
  await expect(Promise.all(answers)).resolves.toMatchObject([{ code: "unknown_outcome" }, { code: "unknown_outcome" }]);

  const [refused, accepted] = page.heard("cmd");
  page.say({ t: "ack", id: refused?.id ?? "", ok: false, code: "too_old", text: "the command arrived 9 s late, nothing was done" });
  page.say({ t: "ack", id: accepted?.id ?? "", ok: true, code: "", text: "" }); // `trade` shows what it has done

  expect(texts()).toEqual(["the command arrived 9 s late, nothing was done"]);
});

test.each([
  ["before the first snapshot", () => page.sockets.last.accept()],
  ["while the connection is gone", () => (page.greet(), page.sockets.last.break())],
  [
    "when the connection is back but the snapshot is not",
    () => {
      page.greet();
      page.sockets.last.break();
      vi.advanceTimersByTime(250);
      page.sockets.last.accept();
      page.say(says.hello(), says.status());
    },
  ],
  [
    "while old prices are on the screen",
    () => {
      page.greet();
      page.say(says.live(3)); // one is missing, and the new snapshot does not come
      vi.advanceTimersByTime(1000);
    },
  ],
])("a command %s is refused by the page itself", async (_when, prepare) => {
  prepare();

  const answer = page.session.command({ c: "flatten", symbol: "MES" });

  await expect(answer).resolves.toMatchObject({ ok: false, code: "not_connected" });
  expect(page.heard("cmd")).toEqual([]);
});

test.each([
  ["on a fresh page", () => undefined],
  [
    "after a reconnect",
    () => {
      page.greet();
      page.sockets.last.break();
      vi.advanceTimersByTime(250);
    },
  ],
])("%s no command goes out before the server has told which account is active", async (_when, prepare) => {
  prepare();
  page.sockets.last.accept();
  page.say(says.hello({ nowMs: page.nowMs() }), says.status(), says.snap(1, { nowMs: page.nowMs() }));
  expect(state.connection.value).toBe("live");

  const answer = page.session.command({ c: "flatten", symbol: "MES" });

  await expect(answer).resolves.toMatchObject({ ok: false, code: "not_connected", text: "Not connected. Nothing was sent." });
  expect(page.heard("cmd")).toEqual([]);
  page.say(says.trade({ account: "real" }));
  void page.session.command({ c: "flatten", symbol: "MES" });
  expect(page.heard("cmd")).toMatchObject([{ account: "real" }]);
});

// --- what the server wants to say ---

test("notes of the server are shown", () => {
  page.greet();

  page.say({ t: "note", level: "good", text: "Bought 1 MES at 6910.25", nowMs: page.nowMs() });

  expect(state.toasts.value).toMatchObject([{ level: "good", text: "Bought 1 MES at 6910.25" }]);
});

test("armed entries that a restart of the server has swallowed are reported once", () => {
  const rule = { mode: "swing", ticks: 20, r: 2 } as const;
  const armed = [{ id: "a", symbol: "MES", side: 1, quantity: 1, bar: says.NOW_MS / 1000, rule, reverse: false }] as const;
  page.greet();
  page.say(says.trade({ armed }));
  page.sockets.last.break();
  vi.advanceTimersByTime(250);

  page.greet();
  page.say(says.trade({ positions: [positionOf(1)] }));

  expect(texts()).toEqual([
    "The armed entry is gone, probably because the server was restarted. Arm it again if you still want it.",
  ]);
});

test("taking an armed entry back is no reason to say anything", () => {
  const rule = { mode: "swing", ticks: 20, r: 2 } as const;
  page.greet();
  page.say(says.trade({ armed: [{ id: "a", symbol: "MES", side: 1, quantity: 1, bar: 3000, rule, reverse: false }] }));

  page.say(says.trade());

  expect(texts()).toEqual([]);
});

test("another account is said out loud, whether another page has changed it or a restart", () => {
  page.greet();

  page.say(says.trade({ account: "real" }));
  expect(texts()).toEqual(["The server is on the real account now."]);

  page.sockets.last.break();
  vi.advanceTimersByTime(250);
  page.greet();
  expect(texts().slice(1)).toEqual(["The server is on the paper account now."]);
});

test("a change of the account is no news to the page that has asked for it", async () => {
  page.greet();
  const answer = page.session.switchAccount("real", true);

  page.say(says.trade({ account: "real" }));
  page.say({ t: "ack", id: page.heard("account")[0]?.id ?? "", ok: true, code: "", text: "" });

  await expect(answer).resolves.toMatchObject({ ok: true });
  expect(texts()).toEqual([]);
});

test("a change of the account that comes after the page has given up waiting for it is said out loud", async () => {
  page.greet();
  const answer = page.session.switchAccount("real", true);
  await vi.advanceTimersByTimeAsync(8000);
  await expect(answer).resolves.toMatchObject({ code: "unknown_outcome" });

  page.say(says.trade({ account: "real" }));

  expect(texts()).toEqual(["The server is on the real account now."]);
});

// --- trouble ---

test("damaged messages are reported once for each kind of damage and do no harm", () => {
  const log = vi.spyOn(console, "error").mockImplementation(() => undefined);
  page.greet();

  for (let count = 0; count < 5; count += 1) page.sockets.last.say("{");
  page.sockets.last.say({ t: "live", seq: "2" });
  page.say(says.live(2, { bars: says.running(27_620) }));

  expect(log).toHaveBeenCalledTimes(2);
  expect(state.lastPrice.value).toBe(27_620);
  expect(state.connection.value).toBe("live");
});

test("a chart that fails does not stop the prices", () => {
  const log = vi.spyOn(console, "error").mockImplementation(() => undefined);
  page.greet();
  const fail = (): never => {
    throw new Error("the chart is broken");
  };
  const stop = live.store.subscribe({ onReset: fail, onBars: fail });

  page.say(says.live(2, { bars: says.running(27_620), quote: [27_620, 27_621] }));
  page.say(says.live(3, { bars: says.running(27_625), quote: [27_625, 27_626] }));
  expect([state.lastPrice.value, state.bid.value, state.ask.value]).toEqual([27_625, 27_625, 27_626]);
  page.sockets.last.break();
  vi.advanceTimersByTime(250);
  page.greet();

  expect(state.connection.value).toBe("live");
  expect(state.lastPrice.value).toBe(27_610);
  expect(log).toHaveBeenCalledOnce();
  stop();
});

/** A part of the page that breaks at every change of this signal, until it is stopped. */
function breakOn(what: string, followed: ReadonlySignal<unknown>): () => void {
  let isNew = true;
  return effect(() => {
    void followed.value;
    if (!isNew) throw new Error(`cannot show ${what}`);
    isNew = false;
  });
}

test.each([
  ["the greeting", state.hello],
  ["the connection", state.connection],
  ["the chart", state.market],
  ["the price", state.lastPrice],
  ["the desk", state.trade],
])("a part of the page that breaks on %s stops neither the chart nor the next connection", async (what, followed) => {
  const log = vi.spyOn(console, "error").mockImplementation(() => undefined);
  const stop = breakOn(what, followed);

  page.greet();
  vi.advanceTimersByTime(5000);
  page.say(says.status());
  vi.advanceTimersByTime(5000);
  expect(state.connection.value).toBe("live");
  expect(page.heard("watch")).toHaveLength(1);

  const answer = page.session.command({ c: "flatten", symbol: "MES" });
  page.sockets.last.break();
  await expect(answer).resolves.toMatchObject({ code: "unknown_outcome" });
  vi.advanceTimersByTime(250);
  page.greet();

  expect(state.connection.value).toBe("live");
  expect(state.lastPrice.value).toBe(27_610);
  expect(page.heard("watch")).toHaveLength(1);
  expect(log).toHaveBeenCalledOnce();
  stop();
});

test("a new build of the server: the page loads itself again, once", () => {
  page.sockets.last.accept();
  page.say(says.hello({ build: "newer" }));

  expect(page.reload).toHaveBeenCalledOnce();
  expect(page.heard("watch")).toEqual([]);
  vi.advanceTimersByTime(60_000);
  expect(page.reload).toHaveBeenCalledOnce();
});

test("when that has not helped the page works on and says so", () => {
  sessionStorage.setItem("pachart.reloadedFor", `${PROTOCOL_VERSION}/newer`);
  page.sockets.last.accept();

  page.say(says.hello({ build: "newer" }), says.status(), says.snap(1));

  expect(page.reload).not.toHaveBeenCalled();
  expect(state.connection.value).toBe("live");
  expect(texts()).toEqual(["This page and the server are from different builds. Load this page again."]);
});

test("with another version of the protocol the page does nothing, says so and waits for a server that fits", () => {
  sessionStorage.setItem("pachart.reloadedFor", `${PROTOCOL_VERSION + 1}/test`);
  page.sockets.last.accept();
  page.say(says.hello({ version: PROTOCOL_VERSION + 1 }));

  expect(line.isMisfit.value).toBe(true);
  expect(page.heard("watch")).toEqual([]);

  page.sockets.last.break();
  vi.advanceTimersByTime(250);
  page.greet();
  expect(line.isMisfit.value).toBe(false);
  expect(state.connection.value).toBe("live");
});
