// @vitest-environment happy-dom
import { expect, test } from "vitest";
import { warnings } from "../../src/panel/warnings.ts";
import type { Alert, NoteLevel, Trade } from "../../src/protocol.ts";
import { trade } from "../../src/state.ts";
import { EMPTY_TRADE, positionOf } from "../fake_page.ts";
import { openStage } from "./stage.ts";

const alert = (kind: Alert["kind"], level: NoteLevel, text = "a text"): Alert => ({ kind, subject: "MES", level, text, orderIds: [], missing: null });
const listFor = (values: Partial<Trade>): readonly string[] => {
  openStage(null, () => (trade.value = { ...EMPTY_TRADE, ...values }));
  return warnings.value.map(({ kind, level, text }) => `${kind} ${level}: ${text}`);
};
const blocked = { ...EMPTY_TRADE.day, blocked: "the loss of today is $302.18, the limit $300.00, no more entries" };

test("without anything to say there are none", () => {
  expect(listFor({})).toEqual([]);
});

test("the worst comes first, those of one level stay in the order of the server, the limit of the day comes last", () => {
  const alerts = [alert("roll", "warn", "b"), alert("mismatch", "info", "d"), alert("overdue", "bad", "a"), alert("flatten", "warn", "c")];

  expect(listFor({ alerts, day: blocked })).toEqual([
    "overdue bad: A",
    "roll warn: B",
    "flatten warn: C",
    "mismatch info: D",
    "blocked warn: The loss of today is $302.18, the limit $300.00, no more entries",
  ]);
});

test("a position that the trader keeps over the break is not announced as one that will be closed", () => {
  const flatten = { at: 90_000, isKept: true };
  const alerts = [alert("flatten", "warn", "MES long 1 will be closed at 22:50"), alert("mismatch", "warn")];

  expect(listFor({ alerts, flatten, positions: [positionOf(1)] })).toEqual(["mismatch warn: A text", "kept info: Open positions stay open over the break."]);
  expect(listFor({ alerts: [], flatten, positions: [] })).toEqual([]);
  expect(listFor({ alerts: [], flatten: { at: 90_000, isKept: false }, positions: [positionOf(1)] })).toEqual([]);
});

test("a page without the desk has none", () => {
  openStage(null, () => (trade.value = null));

  expect(warnings.value).toEqual([]);
});

const closing = (subject: string, text = `${subject} is closed at 22:55, before the break at 23:00`, level: NoteLevel = "warn"): Alert => ({ ...alert("flatten", level, text), subject });

test("symbols that are closed together before the break share one warning, so that the position stays in sight", () => {
  const all = "MES, ES and MNQ are closed at 22:55, before the break at 23:00";

  expect(listFor({ alerts: [closing("MES")] })).toEqual(["flatten warn: MES is closed at 22:55, before the break at 23:00"]);
  expect(listFor({ alerts: [closing("MES"), closing("MNQ")] })).toEqual(["flatten warn: MES and MNQ are closed at 22:55, before the break at 23:00"]);
  expect(listFor({ alerts: [closing("MES"), alert("mismatch", "warn"), closing("ES"), closing("MNQ")] })).toEqual([`flatten warn: ${all}`, "mismatch warn: A text"]);
});

test("what the account does not hold is told of each symbol by itself", () => {
  const gone = "is not closed before the break at 23:00: the account does not hold it";

  expect(listFor({ alerts: [closing("MES", `MES ${gone}`), closing("MNQ", `MNQ ${gone}`)] })).toEqual([`flatten warn: MES ${gone}`, `flatten warn: MNQ ${gone}`]);
});

test("symbols of which something else has to be said keep warnings of their own", () => {
  const gone = "was not closed before the break: the account does not hold it";
  const alerts = [
    closing("MES", "MES is still open and the market closes at 23:00", "bad"),
    closing("ES"),
    closing("NQ", `NQ ${gone}`, "bad"),
    closing("MNQ", `MNQ ${gone}`, "bad"),
  ];

  expect(listFor({ alerts })).toEqual([
    "flatten bad: MES is still open and the market closes at 23:00",
    `flatten bad: NQ ${gone}`,
    `flatten bad: MNQ ${gone}`,
    "flatten warn: ES is closed at 22:55, before the break at 23:00",
  ]);
});
