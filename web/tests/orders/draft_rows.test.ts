import { expect, test, vi } from "vitest";
import { draftRow, type Offer, pairRows, type PairFacts, type PriceDraftFacts } from "../../src/orders/draft_rows.ts";
import type { Row } from "../../src/orders/rows.ts";
import { MES } from "../fake_page.ts";

const grip = { move: vi.fn(), drop: vi.fn(), cancel: vi.fn() };

const offer = (type: Offer["type"], values: Partial<Offer> = {}): Offer => ({ type, intent: "open", obstacle: "", ...values });

const draft = (values: Partial<PriceDraftFacts> = {}): Row =>
  draftRow(27620, {
    grid: MES,
    quantity: 1,
    buy: offer("LMT"),
    sell: offer("STP"),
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
const obstacles = (row: Row | undefined): readonly string[] => (row?.keys ?? []).map((key) => key.obstacle);

test("a price that is being chosen is a dashed line with an order for each side", () => {
  const row = draft();

  expect(row).toMatchObject({ key: "draft", kind: "draft", tone: "entry", price: 27620, name: "6905.00", grip, side: null });
  expect(row.strokes).toEqual([{ price: 27620, dash: "dashed", isThin: false, label: "hollow" }]);
  expect(keyTexts(row)).toEqual(["Buy limit 1", "Sell stop 1", "×"]);
  expect(row.keys.map((key) => key.look)).toEqual(["buy", "sell", "close"]);
  expect(row.keys.map((key) => key.title)).toEqual(["Buy limit 1 at 6905.00", "Sell stop 1 at 6905.00", "Remove this price"]);
});

test("above the market the orders have other names", () => {
  expect(keyTexts(draft({ buy: offer("STP"), sell: offer("LMT"), quantity: 3 }))).toEqual(["Buy stop 3", "Sell limit 3", "×"]);
});

test("more contracts in the direction of the position are an order like any other", () => {
  expect(draft({ buy: offer("LMT", { intent: "add" }) }).keys[0]).toMatchObject({ text: "Buy limit 1", title: "Buy limit 1 at 6905.00" });
});

test.each([
  ["exit", "STP", "Exit at stop", "Exit with a stop at 6905.00"],
  ["reverse", "STP", "Reverse at stop", "Exit with a stop at 6905.00 and sell 2 there"],
  ["target", "LMT", "Set target", "Set the target of the position at 6905.00"],
] as const)("against the position a key says what becomes of it: %s", (intent, type, text, title) => {
  expect(draft({ quantity: 2, sell: offer(type, { intent }) }).keys[1]).toMatchObject({ text, title, look: "sell" });
});

test("a position that was sold is left and turned around by buying", () => {
  const texts = (intent: Offer["intent"]): string | undefined => draft({ buy: offer("STP", { intent }) }).keys[0]?.title;

  expect(texts("exit")).toBe("Exit with a stop at 6905.00");
  expect(texts("reverse")).toBe("Exit with a stop at 6905.00 and buy 1 there");
});

test("an order that is not possible says why, the other one can still be sent", () => {
  const row = draft({ sell: offer("LMT", { intent: "target", obstacle: "To take profit there, move the target." }) });

  expect(keyTexts(row)).toEqual(["Buy limit 1", "Set target", "×"]);
  expect(obstacles(row)).toEqual(["", "To take profit there, move the target.", ""]);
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
  const obstacle = "Orders are not connected.";
  const row = draft({ remove, buy: offer("LMT", { obstacle }), sell: offer("STP", { obstacle }) });

  row.keys.at(-1)?.press();

  expect(obstacles(row)).toEqual([obstacle, obstacle, ""]);
  expect(remove).toHaveBeenCalledOnce();
});

test("while an order of the draft is on its way no second one can be sent", () => {
  const row = draft({ isBusy: true });

  expect(obstacles(row)).toEqual(["Waiting for the server.", "Waiting for the server.", ""]);
  expect(row.state).toBe("pending");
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

  expect(upper?.keys.map((key) => [key.title, key.obstacle])).toEqual([
    ["Send both orders", "Only without a position."],
    ["Remove both lines", ""],
  ]);
  expect(obstacles(pair({ isBusy: true })[0])).toEqual(["Waiting for the server.", ""]);
});
