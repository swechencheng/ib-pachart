import { expect, test, vi } from "vitest";
import { draftRow, pairRows, type PairFacts, type PriceDraftFacts } from "../../src/orders/draft_rows.ts";
import type { Row } from "../../src/orders/rows.ts";
import { MES } from "../fake_page.ts";

const grip = { move: vi.fn(), drop: vi.fn(), cancel: vi.fn() };

const draft = (values: Partial<PriceDraftFacts> = {}): Row =>
  draftRow(27620, {
    grid: MES,
    quantity: 1,
    buyType: "LMT",
    sellType: "STP",
    obstacle: "",
    isBusy: false,
    enter: vi.fn(),
    remove: vi.fn(),
    grip,
    ...values,
  });

const pair = (values: Partial<PairFacts> = {}): readonly Row[] =>
  pairRows(
    { upper: 27653, lower: 27608 },
    { grid: MES, tickValue: 1.25, quantity: 2, obstacle: "", isBusy: false, enter: vi.fn(), remove: vi.fn(), upperGrip: grip, lowerGrip: grip, ...values },
  );

const keyTexts = (row: Row | undefined): readonly string[] => (row?.keys ?? []).map((key) => key.text);

test("a price that is being chosen is a dashed line with an order for each side", () => {
  const row = draft();

  expect(row).toMatchObject({ key: "draft", kind: "draft", tone: "entry", price: 27620, name: "6905.00", grip, side: null });
  expect(row.strokes).toEqual([{ price: 27620, dash: "dashed", isThin: false, label: "hollow" }]);
  expect(keyTexts(row)).toEqual(["Buy limit 1", "Sell stop 1", "×"]);
  expect(row.keys.map((key) => key.look)).toEqual(["buy", "sell", "close"]);
});

test("above the market the orders have other names", () => {
  expect(keyTexts(draft({ buyType: "STP", sellType: "LMT", quantity: 3 }))).toEqual(["Buy stop 3", "Sell limit 3", "×"]);
});

test("a key sends what is written on it", () => {
  const enter = vi.fn();
  const [buy, sell] = draft({ enter }).keys;

  buy?.press();
  sell?.press();

  expect(enter.mock.calls).toEqual([
    [1, "LMT", 27620],
    [-1, "STP", 27620],
  ]);
});

test("the last key takes the draft away, whatever keeps the orders from being sent", () => {
  const remove = vi.fn();
  const { keys } = draft({ remove, obstacle: "Orders are not connected." });

  keys.at(-1)?.press();

  expect(keys.map((key) => key.isOff)).toEqual([true, true, false]);
  expect(keys[0]?.title).toBe("Orders are not connected.");
  expect(remove).toHaveBeenCalledOnce();
});

test("while an order of the draft is on its way no second one can be sent", () => {
  expect(draft({ isBusy: true }).keys.map((key) => key.isOff)).toEqual([true, true, false]);
  expect(draft({ isBusy: true }).state).toBe("pending");
});

test("a pair is a buy stop above and a sell stop below that each know the risk", () => {
  const [upper, lower] = pair();

  expect(upper).toMatchObject({ key: "pair-upper", price: 27653, side: -1, name: "Buy stop 2", amount: "risk $112.50" });
  expect(lower).toMatchObject({ key: "pair-lower", price: 27608, side: 1, name: "Sell stop 2", amount: "risk $112.50" });
  expect(keyTexts(upper)).toEqual(["Set both", "×"]);
  expect(keyTexts(lower)).toEqual([]);
});

test("the pair is sent with the prices on the chart", () => {
  const enter = vi.fn();

  pair({ enter })[0]?.keys[0]?.press();

  expect(enter).toHaveBeenCalledExactlyOnceWith(27653, 27608);
});

test("a pair that is not possible says why and can still be taken away", () => {
  const [upper] = pair({ obstacle: "Only without a position." });

  expect(upper?.keys.map((key) => [key.title, key.isOff])).toEqual([
    ["Only without a position.", true],
    ["Remove both lines", false],
  ]);
});
