// @vitest-environment happy-dom
import { expect, test } from "vitest";
import { Alerts } from "../../src/panel/alerts.tsx";
import type { Alert, Missing, Position, Trade } from "../../src/protocol.ts";
import { trade } from "../../src/state.ts";
import { CONTRACT, positionOf } from "../fake_page.ts";
import { longTrade } from "../orders/build.ts";
import { click, openStage, type Stage, strike, typeInto } from "./stage.ts";

const TEXT = "The account holds 0 MESH7, this desk 2: the stop and the target still work and would open a new position";
const BOOK = "Book it and cancel its orders";
const OLD = { contractId: 10, contract: "MESZ6" } as const;

const lacks = (quantity: number, contractId: number = CONTRACT.id): Alert => {
  const missing: Missing = { contractId, quantity };
  return { kind: "mismatch", subject: "MES", level: "bad", text: TEXT, orderIds: [], missing };
};
/** Long 2 here, and the account does not hold so many of them. */
const closed = (quantity = 2, values: Partial<Trade> = {}): Trade => longTrade({ alerts: [lacks(quantity)], ...values });
const open = (value: Trade): Stage => openStage(<Alerts />, () => (trade.value = value));
const names = (stage: Stage): readonly (string | null)[] => stage.all("button").map((key) => key.textContent);
const price = (stage: Stage): HTMLInputElement => stage.get<HTMLInputElement>('input[aria-label="Price at which it was closed"]');
const ask = async (stage: Stage): Promise<void> => {
  stage.frame(() => stage.key("It was closed elsewhere").click());
  await stage.pass(300); // the key has just appeared
};

test("when the account holds fewer contracts the warning asks whether they were closed elsewhere", async () => {
  const stage = open(closed());
  expect([stage.text('[role="alert"]'), names(stage), stage.all("input").length]).toEqual([TEXT, ["It was closed elsewhere"], 0]);
  expect(stage.key("It was closed elsewhere").getAttribute("aria-expanded")).toBe("false");

  await ask(stage);

  expect(stage.key("It was closed elsewhere").getAttribute("aria-expanded")).toBe("true");
  expect(names(stage)).toEqual([BOOK, "It was closed elsewhere"]);
  expect([stage.text(".fill-form > span"), price(stage).value]).toEqual(["2 contracts closed at", "6910.00"]);
});

test("the trader says at what price, and the desk hears it once", async () => {
  const stage = open(closed());
  await ask(stage);

  typeInto(price(stage), "6903.25");
  click(stage.key(BOOK));
  await stage.pass(0);

  expect(stage.server.commands).toEqual([{ c: "closedElsewhere", contractId: 11, quantity: 2, price: 27613 }]);
});

test("the price of the trader stays while the market moves", async () => {
  const stage = open(closed());
  await ask(stage);
  strike(price(stage), "ArrowUp");

  stage.frame(() => (trade.value = closed(2, { groups: [] })));

  expect(price(stage).value).toBe("6910.25");
});

test("when only a part is missing the key says that the orders get smaller", async () => {
  const stage = open(closed(1));

  await ask(stage);

  expect(stage.text(".fill-form > span")).toBe("1 contract closed at");
  expect(names(stage)).toEqual(["Book it and reduce its orders", "It was closed elsewhere"]);
});

test("a press that was meant for another number is not taken, and what is typed stays", async () => {
  const stage = open(closed(1));
  await ask(stage);
  typeInto(price(stage), "6903.25");

  stage.frame(() => (trade.value = closed(2)));
  click(stage.key(BOOK));
  await stage.pass(0);
  expect(stage.server.commands).toEqual([]);

  await stage.pass(300);
  click(stage.key(BOOK));
  await stage.pass(0);
  expect(stage.server.commands).toEqual([{ c: "closedElsewhere", contractId: 11, quantity: 2, price: 27613 }]);
});

test("nonsense is not sent", async () => {
  const stage = open(closed());
  await ask(stage);

  for (const text of ["6903.30", "690.25"]) {
    typeInto(price(stage), text);
    stage.frame();

    expect([price(stage).getAttribute("aria-invalid"), stage.key(BOOK).disabled]).toEqual(["true", true]);
    expect(stage.key(BOOK).title).toBe("Price: a multiple of 0.25 near the market.");
  }
});

test("the trader can say it when the reversal of that trade has been filled and the two make zero here", async () => {
  const [long] = longTrade().groups;
  const stage = open(closed(2, { positions: [], groups: [{ ...long!, id: "g2", side: -1 }, long!] }));
  await ask(stage);

  click(stage.key(BOOK));
  await stage.pass(0);

  expect(stage.server.commands).toEqual([{ c: "closedElsewhere", contractId: 11, quantity: 2, price: 27640 }]);
});

const older = (position: Partial<Position> = {}): Trade =>
  longTrade({ positions: [{ ...positionOf(1), ...OLD, ...position }], alerts: [lacks(1, OLD.contractId)] });

test("an older contract is not on the charts: its price is typed, and must be near the entry", async () => {
  const stage = open(older());
  await ask(stage);
  expect([price(stage).value, stage.key(BOOK).title]).toEqual(["", "Type the price first."]);

  typeInto(price(stage), "5000");
  stage.frame();
  expect(stage.key(BOOK).disabled).toBe(true);
  typeInto(price(stage), "6903.25");
  stage.frame();
  click(stage.key(BOOK));
  await stage.pass(0);

  expect(stage.server.commands).toEqual([{ c: "closedElsewhere", contractId: 10, quantity: 1, price: 27613 }]);
});

test("two contracts of the same index are asked about one by one", async () => {
  const positions = [positionOf(2), { ...positionOf(1), ...OLD }];
  const stage = open(longTrade({ positions, alerts: [lacks(2), lacks(1, OLD.contractId)] }));
  const [, second] = stage.all(".alert");

  stage.frame(() => second?.querySelector("button")?.click());

  expect(stage.all(".alert").map((alert) => alert.querySelector(".fill-form > span")?.textContent)).toEqual([undefined, "1 contract closed at"]);
});

test("without the broker nobody knows what the account holds", async () => {
  const stage = open(closed(2, { link: "down" }));
  await ask(stage);

  expect(stage.key(BOOK).title).toBe("Orders are not connected.");
});

test("there is nothing to say about a position that has just gone, or whose index is not set up here", () => {
  expect(names(open(closed(2, { positions: [], groups: [] })))).toEqual([]);
  expect(names(open(older({ symbol: "CL" })))).toEqual([]);
});
