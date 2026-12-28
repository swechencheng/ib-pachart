// @vitest-environment happy-dom
import { expect, test } from "vitest";
import { Alerts } from "../../src/panel/alerts.tsx";
import type { Alert, Leg, Trade } from "../../src/protocol.ts";
import { connection, hello, trade } from "../../src/state.ts";
import { answerQuestion, EMPTY_TRADE, MES, positionOf, RULE } from "../fake_page.ts";
import { group, leg, longTrade, openGroup, tradeOf } from "../orders/build.ts";
import { click, openStage, type Stage, strike, typeInto } from "./stage.ts";

const alert = (kind: Alert["kind"], subject: string, values: Partial<Alert> = {}): Alert => ({ kind, subject, level: "bad", text: "something is wrong", orderIds: [], missing: null, ...values });
const open = (value: Trade): Stage => openStage(<Alerts />, () => (trade.value = value));
const keys = (stage: Stage): readonly string[] => stage.all("button").map((key) => `${key.textContent}${key.hasAttribute("disabled") ? " (off)" : ""}`);
const send = async (stage: Stage, name: string): Promise<unknown> => {
  click(stage.key(name));
  await stage.pass(0);
  return stage.server.commands.at(-1);
};

test("as long as all is well there is nothing", () => {
  expect(open(EMPTY_TRADE).root.childElementCount).toBe(0);
});

test("a warning is told at once also to those who do not see it, and its colour says how bad it is", () => {
  const stage = open(longTrade({ alerts: [alert("mismatch", "MES", { level: "warn", text: "MESH7: the account holds 3, our own trades make 1" })] }));

  expect(stage.text('[role="alert"]')).toBe("MESH7: the account holds 3, our own trades make 1");
  expect(stage.get(".alert").dataset["level"]).toBe("warn");
  expect(keys(stage)).toEqual([]);
});

test("a position without a stop gets one, or is closed", async () => {
  const stage = open(longTrade({ alerts: [alert("unprotected", "o")] }));
  expect(keys(stage)).toEqual(["Protect now", "Close"]);
  expect(stage.key("Protect now").title).toBe("Places a stop and a target as chosen in the ticket");

  expect(await send(stage, "Protect now")).toEqual({ c: "protect", groupId: "o", rule: RULE, stop: null });
  expect(await send(stage, "Close")).toEqual({ c: "flatten", symbol: "MES" });
});

test("the keys of a warning act on its own symbol, not on the one on the charts", async () => {
  const stage = open(tradeOf([{ ...openGroup("n"), symbol: "NQ" }], { alerts: [alert("unprotected", "n")] }));

  const rule = { ...RULE, ticks: 80 }; // 20 ticks are nothing in the Nasdaq
  expect(await send(stage, "Protect now")).toEqual({ c: "protect", groupId: "n", rule, stop: null });
  expect(await send(stage, "Close")).toEqual({ c: "flatten", symbol: "NQ" });
});

test("a trade in a symbol that is not set up any more can be closed from its warning", async () => {
  const stage = open(tradeOf([{ ...openGroup("n"), symbol: "NQ" }], { alerts: [alert("retired", "NQ")] }));
  expect(keys(stage)).toEqual(["Close"]);

  expect(await send(stage, "Close")).toEqual({ c: "flatten", symbol: "NQ" });
});

test("two trades against each other can be closed from their warning", async () => {
  const stage = open(tradeOf([], { alerts: [alert("opposed", "MES")] }));

  expect(await send(stage, "Close")).toEqual({ c: "flatten", symbol: "MES" });
});

test("a warning about a trade that is no longer there has nothing to close", () => {
  expect(keys(open(tradeOf([], { alerts: [alert("overdue", "gone")] })))).toEqual([]);
});

test("that the roll waits for the open trades is only told: until they are closed no key could roll", () => {
  const text = "MESH7 expires soon: the roll waits until your trades in it are closed";
  const stage = open(longTrade({ alerts: [alert("roll", "MES", { text })] }));

  expect(stage.text(".alert")).toBe(text);
  expect(keys(stage)).toEqual([]);
});

test("a position can be kept over the break, and that can be taken back", async () => {
  const stage = open(longTrade({ alerts: [alert("flatten", "MES")], flatten: { at: 90_000, isKept: false } }));
  expect(await send(stage, "Keep position")).toEqual({ c: "keepPosition", keep: true });

  stage.frame(() => (trade.value = longTrade({ flatten: { at: 90_000, isKept: true } })));
  await stage.pass(300);
  expect(await send(stage, "Close as planned")).toEqual({ c: "keepPosition", keep: false });
});

test("in the break nothing can be kept any more: what is still open is only told", () => {
  const text = "MES could not be closed before the break: it is closed when the market opens at 00:00";
  const stage = open(longTrade({ alerts: [alert("flatten", "MES", { text })], flatten: null }));

  expect(stage.text(".alert")).toBe(text);
  expect(keys(stage)).toEqual([]);
});

const closing = (symbol: string, text = `${symbol} is closed at 22:55, before the break at 23:00`): Alert => alert("flatten", symbol, { level: "warn", text });

test("with trades in several symbols the key keeps all of them, and says so", () => {
  const stage = open(longTrade({ alerts: [closing("MES"), closing("MNQ")], flatten: { at: 90_000, isKept: false } }));

  expect(stage.text(".alert p")).toBe("MES and MNQ are closed at 22:55, before the break at 23:00");
  expect(keys(stage)).toEqual(["Keep positions"]);
});

test("that key stays the same one while the symbols end one by one, so that a press which is under way still counts", () => {
  const flatten = { at: 90_000, isKept: false };
  const stage = open(longTrade({ alerts: [closing("MES"), closing("ES"), closing("MNQ")], flatten }));
  const key = stage.key("Keep positions");

  stage.frame(() => (trade.value = longTrade({ alerts: [closing("ES"), closing("MNQ")], flatten })));
  expect(stage.text(".alert p")).toBe("ES and MNQ are closed at 22:55, before the break at 23:00");
  expect(stage.key("Keep positions")).toBe(key);

  stage.frame(() => (trade.value = longTrade({ alerts: [closing("MNQ")], flatten })));
  expect(stage.key("Keep position")).toBe(key);
});

test("symbols with different things to expect before the break have a box each", () => {
  const flatten = { at: 90_000, isKept: false };
  const texts = ["NQ", "MNQ"].map((symbol) => `${symbol} is not closed before the break at 23:00: the account does not hold it`);
  const [first = "", second = ""] = texts;
  const stage = open(longTrade({ alerts: [closing("MES"), closing("NQ", first), closing("MNQ", second)], flatten }));
  const told = (): readonly (string | null)[] => stage.all(".alert p").map((line) => line.textContent);
  expect(told()).toEqual(["MES is closed at 22:55, before the break at 23:00", ...texts]);

  stage.frame(() => (trade.value = longTrade({ alerts: [closing("NQ", first), closing("MNQ", second)], flatten })));
  expect(told()).toEqual(texts);
});

test("the limit of the day can be passed over where the account allows it", async () => {
  const day = { ...EMPTY_TRADE.day, blocked: "3 losing trades today, no more entries" };
  const stage = open({ ...EMPTY_TRADE, day });
  expect(await send(stage, "Trade on today")).toEqual({ c: "override" });

  stage.frame(() => (trade.value = { ...EMPTY_TRADE, day, limits: { ...EMPTY_TRADE.limits, canOverride: false } }));

  expect(keys(stage)).toEqual([]);
  expect(stage.text(".alert")).toBe("3 losing trades today, no more entries");
});

test("the other account can have the same warning: a press right after the change was not meant for it", async () => {
  const day = { ...EMPTY_TRADE.day, blocked: "3 losing trades today, no more entries" };
  const stage = open({ ...EMPTY_TRADE, day });

  stage.frame(() => (trade.value = { ...EMPTY_TRADE, account: "real", day }));
  expect(await send(stage, "Trade on today")).toBeUndefined();

  await stage.pass(300);
  expect(await send(stage, "Trade on today")).toEqual({ c: "override" });
});

test("without the broker nothing can be sent there, but the desk still listens; without the server nothing works", () => {
  const day = { ...EMPTY_TRADE.day, blocked: "3 losing trades today, no more entries" };
  const alerts = [alert("unprotected", "o"), alert("flatten", "MES")];
  const stage = open(longTrade({ alerts, day, link: "down", flatten: { at: 90_000, isKept: false } }));
  expect(keys(stage)).toEqual(["Protect now (off)", "Close (off)", "Keep position", "Trade on today"]);
  expect(stage.key("Close").title).toBe("Orders are not connected.");

  stage.frame(() => (connection.value = "lost"));
  expect(keys(stage)).toEqual(["Protect now (off)", "Close (off)", "Keep position (off)", "Trade on today (off)"]);
  expect(stage.key("Trade on today").title).toBe("Not connected to the server.");
});

// --- orders that the ledger does not know ---

const strangers = (...orderIds: readonly number[]): Trade => tradeOf([], { alerts: [alert("stranger", "s", { orderIds })], positions: [positionOf(1)] });

test("orders that the desk does not know are cancelled, but only after a yes: they may protect something", async () => {
  const stage = open(strangers(12, 13));
  expect(keys(stage)).toEqual(["Cancel them"]);

  for (const isWanted of [false, true]) {
    click(stage.key("Cancel them"));
    expect(answerQuestion(isWanted)).toBe("Remove the orders?");
    await stage.pass(500);
  }

  expect(stage.server.commands).toEqual([{ c: "cancel", orderIds: [12, 13], force: false }]);
});

test("while they are being cancelled their key stays in its place", () => {
  const stage = open(strangers(12, 13));

  stage.frame(() => (trade.value = strangers()));

  expect(keys(stage)).toEqual(["Cancel them (off)"]);
  expect(stage.key("Cancel them").title).toBe("They are being cancelled already.");
});

test("they are at the broker, so nothing can be done about them without him", () => {
  const stage = open({ ...strangers(12), link: "down" });

  expect(stage.key("Cancel them").title).toBe("Orders are not connected.");
});

// --- nobody knows what became of an order ---

const lost = (...legs: readonly Leg[]): Trade =>
  longTrade({ groups: [group("x", legs.map((item) => ({ ...item, status: "unknown" as const })), { open: 2 })], alerts: [alert("unknown", "x")] });
const stop = leg(12, "stop", 27614);
const target = leg(11, "target", 27671);
const price = (stage: Stage): HTMLInputElement => stage.get<HTMLInputElement>('input[aria-label="Price of the fill"]');
const ask = (stage: Stage): void => stage.frame(() => stage.key("It was filled").click());

test("orders that are gone are settled with one key", async () => {
  const stage = open(lost(stop, target));
  expect(keys(stage)).toEqual(["It was filled", "It is gone"]);
  expect(stage.key("It is gone").title).toBe("None of these orders was filled");

  expect(await send(stage, "It is gone")).toEqual({ c: "settle", groupId: "x", orderId: null, price: null });
});

test("one that was filled asks for the price and begins with that of the order", async () => {
  const stage = open(lost(stop));
  expect(stage.all("input")).toHaveLength(0);

  ask(stage);
  expect(stage.key("It was filled").getAttribute("aria-expanded")).toBe("true");
  expect(price(stage).value).toBe("6903.50");
  typeInto(price(stage), "6903.25");
  await stage.pass(300); // the key has just appeared

  expect(await send(stage, "Save the fill")).toEqual({ c: "settle", groupId: "x", orderId: 12, price: 27613 });
  ask(stage);
  expect(stage.all("input")).toHaveLength(0);
});

test("with several unknown orders the trader says which one it was", async () => {
  const stage = open(lost(stop, target));
  ask(stage);
  await stage.pass(300);
  expect(stage.key("Save the fill").title).toBe("Choose the order first.");
  expect(stage.key("Save the fill").disabled).toBe(true);

  stage.frame(() => stage.key("Target 6917.75").click());
  expect(stage.key("Target 6917.75").getAttribute("aria-pressed")).toBe("true");
  expect(price(stage).value).toBe("6917.75");

  expect(await send(stage, "Save the fill")).toEqual({ c: "settle", groupId: "x", orderId: 11, price: 27671 });
});

test("a market order has no price to begin with, and nonsense is not sent", async () => {
  const stage = open(lost(leg(31, "exit", null, { type: "MKT" })));
  ask(stage);
  await stage.pass(300);
  expect(price(stage).value).toBe("");
  expect(stage.key("Save the fill").title).toBe("Type the price of the fill first.");

  typeInto(price(stage), "6903.30");
  stage.frame();
  expect(price(stage).getAttribute("aria-invalid")).toBe("true");
  expect(stage.key("Save the fill").disabled).toBe(true);

  typeInto(price(stage), "6903.25");
  stage.frame();
  expect(stage.key("Save the fill").disabled).toBe(false);
});

test("a price far away from that of the order is a slip; for a market order the market counts", () => {
  for (const order of [stop, leg(31, "exit", null, { type: "MKT" })]) {
    const stage = open(lost(order));
    ask(stage);

    typeInto(price(stage), "690.25");
    stage.frame();

    expect(stage.key("Save the fill").title).toBe("Price: a multiple of 0.25 near the market.");
  }
});

test("nobody knows how far is too far for a market order in a symbol that is not on the charts", () => {
  const market = { ...leg(31, "exit", null, { type: "MKT" }), status: "unknown" as const };
  const stage = openStage(<Alerts />, () => {
    trade.value = tradeOf([{ ...group("x", [market]), symbol: "NQ" }], { alerts: [alert("unknown", "x")] });
    if (hello.value !== null) hello.value = { ...hello.value, instruments: [MES, { ...MES, symbol: "NQ" }] };
  });
  ask(stage);

  typeInto(price(stage), "25000");
  stage.frame();

  expect(stage.key("Save the fill").title).toBe("");
});

test("once the broker knows its orders again there is none left to be filled", () => {
  const stage = open(lost(stop));

  stage.frame(() => (trade.value = longTrade({ groups: [group("x", [stop])], alerts: [alert("unknown", "x")] })));

  expect(keys(stage)).toEqual(["It is gone"]);
});

test("Escape in the price brings back that of the order", () => {
  const stage = open(lost(stop));
  ask(stage);
  typeInto(price(stage), "6900");

  strike(price(stage), "Escape");

  expect(price(stage).value).toBe("6903.50");
});

test("prices of another symbol are written its own way", () => {
  const values = { ...group("x", [{ ...stop, price: 1234, status: "unknown" as const }]), symbol: "CL" };
  const stage = openStage(<Alerts />, () => {
    trade.value = tradeOf([values], { alerts: [alert("unknown", "x")] });
    if (hello.value !== null) hello.value = { ...hello.value, instruments: [MES, { ...MES, symbol: "CL", tickSize: 0.01 }] };
  });
  ask(stage);

  expect(price(stage).value).toBe("12.34");
});

test("news about the desk leaves the typing alone", () => {
  const stage = open(lost(stop));
  ask(stage);
  const field = price(stage);
  typeInto(field, "6903");

  const known = trade.value;
  stage.frame(() => (trade.value = known === null ? null : { ...known, alerts: [alert("unprotected", "o"), ...known.alerts] }));

  expect(price(stage)).toBe(field);
  expect(field.value).toBe("6903");
});
