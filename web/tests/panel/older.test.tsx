// @vitest-environment happy-dom
import { expect, test } from "vitest";
import { Elsewhere } from "../../src/panel/elsewhere.tsx";
import { OlderContract } from "../../src/panel/older.tsx";
import type { Group, Position, Trade } from "../../src/protocol.ts";
import { connection, hello, trade } from "../../src/state.ts";
import { answerQuestion, MES, positionOf, RULE } from "../fake_page.ts";
import { group, leg, longTrade, openGroup, tradeOf, waitingGroup } from "../orders/build.ts";
import { click, openStage, type Stage } from "./stage.ts";

const older = (values: Group = openGroup()): Group => ({ ...values, contractId: 10 });
const olderPosition: Position = { ...positionOf(2), contractId: 10, contract: "MESZ6" };

const open = (groups: readonly Group[], positions: readonly Position[]): Stage =>
  openStage(<OlderContract />, () => (trade.value = tradeOf(groups, { positions })));
const rows = (stage: Stage): readonly (string | null)[] => stage.all(".older-row").map((row) => row.textContent);

test("as long as everything is in the contract on the charts there is no such block", () => {
  expect(open([openGroup()], [positionOf(2)]).root.childElementCount).toBe(0);
});

test("what is left in the contract before the roll keeps its keys", async () => {
  const stage = open([older()], [olderPosition]);
  expect(stage.text(".older-name")).toBe("Long 2 at 6908.25MESZ6, result unknown");
  expect(rows(stage)).toEqual(["Stop 26903.50×", "Target 26917.75×"]);

  click(stage.key("Cancel Target 2"));
  click(stage.key("Close"));
  await stage.pass(0);

  expect(stage.server.commands).toEqual([
    { c: "cancel", orderIds: [11], force: false },
    { c: "flatten", symbol: "MES" },
  ]);
});

test("while it is being closed nothing in it can be pressed", () => {
  const stage = open([older({ ...openGroup(), isClosing: true })], [olderPosition]);

  expect(stage.all("button").map((key) => key.title)).toEqual(stage.all("button").map(() => "The position is being closed."));
});

test("while one of its trades is being closed the other one can be closed too, or keeps its orders", () => {
  const other = group("p", [leg(22, "stop", 27600)]);
  const stage = open([older({ ...openGroup(), isClosing: true }), older(other)], [olderPosition]);

  expect(stage.all("button").map((key) => [key.getAttribute("aria-label") ?? key.textContent, key.title])).toEqual([
    ["Close", ""],
    ["Cancel Stop 2", "The position is being closed."],
    ["Cancel Stop 1", ""],
    ["Cancel Target 2", "The position is being closed."],
  ]);
});

test("a close that waits for a lost order says so", () => {
  const lost = group("a", [leg(1, "target", 27671), leg(2, "stop", 27614, { status: "unknown" })], { isClosing: true });
  const stage = open([older(lost)], [olderPosition]);

  expect(new Set(stage.all("button").map((key) => key.title))).toEqual(new Set(["The close waits for a lost order."]));
});

test("what the broker said about an order stands behind it", () => {
  const stage = open([older(group("a", [leg(2, "stop", 27614, { note: "Price does not conform" })]))], [olderPosition]);

  expect(stage.get(".older-row").title).toBe("Price does not conform");
});

test("the stop goes only after a question", () => {
  const stage = open([older()], [olderPosition]);

  click(stage.key("Cancel Stop 2"));

  expect(answerQuestion(false)).toBe("Remove the stop?");
});

test("the key says when it closes the new contract too", () => {
  const stage = open([older(), waitingGroup()], [olderPosition]);
  expect(stage.key("Close all").title).toBe("Closes everything in MES and cancels its entries, also in MESH7");

  stage.frame(() => (trade.value = tradeOf([older()], { positions: [olderPosition] })));
  expect(stage.key("Close").title).toBe("");
});

test("a press that was meant for the older contract alone does not close the new one too", async () => {
  const stage = open([older()], [olderPosition]);

  stage.frame(() => (trade.value = tradeOf([older(), waitingGroup()], { positions: [olderPosition] })));
  click(stage.key("Close all"));
  expect(stage.server.commands).toEqual([]);

  await stage.pass(300);
  click(stage.key("Close all"));
  expect(stage.server.commands).toEqual([{ c: "flatten", symbol: "MES" }]);
});

test("orders without a position have no Close, and their contract has no name", () => {
  const stage = open([older(waitingGroup())], []);

  expect(stage.text(".older-line")).toBe("Orders in an older contract");
  expect(stage.all("button").map((key) => key.getAttribute("aria-label"))).toEqual(["Cancel Buy stop 1", "Cancel Stop 1", "Cancel Target 1"]);
});

test("an order at the market and one whose outcome is unknown", () => {
  const legs = [leg(1, "exit", null, { type: "MKT" }), leg(2, "stop", 27614, { status: "unknown" })];
  const stage = open([older(group("a", legs))], [olderPosition]);

  expect(rows(stage)).toEqual(["Stop 1outcome unknown6903.50×", "Sell to close 1at market×"]);
  expect(stage.key("Cancel Stop 1").disabled).toBe(true);
});

test("without the connection nothing can be pressed", () => {
  const stage = open([older()], [olderPosition]);

  stage.frame(() => (connection.value = "lost"));

  expect(stage.all("button").every((key) => (key as HTMLButtonElement).disabled)).toBe(true);
});

// --- other symbols ---

const openElsewhere = (value: Trade): Stage =>
  openStage(<Elsewhere />, () => {
    trade.value = value;
    if (hello.value !== null) hello.value = { ...hello.value, instruments: ["MES", "ES", "MNQ", "NQ"].map((symbol) => ({ ...MES, symbol })) };
  });

test("a position in another symbol is not forgotten: one key brings it onto the chart", () => {
  const elsewhere = { symbol: "MNQ", contractId: 21, contract: "MNQH7" };
  const stage = openElsewhere(longTrade({ positions: [positionOf(2), { ...positionOf(-1), ...elsewhere }] }));
  expect(stage.text(".elsewhere")).toBe("Also open MNQ short 1");

  stage.frame(() => stage.key("MNQ short 1").click());

  expect(stage.server.calls).toEqual(["watch MNQ"]);
});

test("entries that wait in another symbol are named too, whether sent or armed", () => {
  const waiting = { ...waitingGroup(), symbol: "ES", contractId: 31 };
  const armed = { id: "a", symbol: "NQ", side: 1, quantity: 1, bar: 3300, rule: RULE, reverse: false } as const;
  const stage = openElsewhere(tradeOf([waiting], { armed: [armed] }));

  expect(stage.all("button").map((key) => key.textContent)).toEqual(["ES orders", "NQ orders"]);

  stage.frame(() => (trade.value = longTrade()));
  expect(stage.root.childElementCount).toBe(0);
});

test("a symbol that is not set up any more has no chart to go to; a warning tells of its trade", () => {
  const oil = { symbol: "CL", contractId: 41, contract: "CLG7" };

  expect(openElsewhere(longTrade({ positions: [positionOf(2), { ...positionOf(1), ...oil }] })).root.childElementCount).toBe(0);
});
