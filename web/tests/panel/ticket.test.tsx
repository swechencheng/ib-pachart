// @vitest-environment happy-dom
import { expect, test } from "vitest";
import { Ticket } from "../../src/panel/ticket.tsx";
import { reason } from "../../src/panel/faces.ts";
import { chosenQuantity, chosenRule } from "../../src/settings.ts";
import { market, trade } from "../../src/state.ts";
import { EMPTY_TRADE, NASDAQ, RULE } from "../fake_page.ts";
import { longTrade } from "../orders/build.ts";
import { click, openStage, type Stage, strike, typeInto } from "./stage.ts";

const open = (prepare: () => void = () => {}): Stage => openStage(<Ticket />, prepare);
const isPressed = (stage: Stage, name: string): boolean => stage.key(name).getAttribute("aria-pressed") === "true";
const field = (stage: Stage, label: string): HTMLInputElement => stage.get<HTMLInputElement>(`input[aria-label="${label}"]`);
const press = (stage: Stage, name: string): void => stage.frame(() => stage.key(name).click());

// --- contracts ---

test("contracts: one more, one less, within what the server allows", () => {
  const stage = open(() => (trade.value = { ...EMPTY_TRADE, limits: { ...EMPTY_TRADE.limits, maxContracts: 2 } }));
  expect(field(stage, "Contracts").value).toBe("1");
  expect(stage.key("One contract less").disabled).toBe(true);

  press(stage, "One contract more");
  expect(chosenQuantity.value).toEqual({ paper: 2 });
  expect(field(stage, "Contracts").value).toBe("2");
  expect(stage.key("One contract more").disabled).toBe(true);

  press(stage, "One contract less");
  expect(chosenQuantity.value).toEqual({ paper: 1 });
});

test("a typed number counts at once, so that a key pressed next to it already uses it", () => {
  const stage = open();

  typeInto(field(stage, "Contracts"), "3");
  stage.frame();
  click(stage.key("Buy"));

  expect(stage.server.commands).toMatchObject([{ c: "market", quantity: 3 }]);
});

test("an empty or impossible number keeps entries away and says what is wrong; leaving the field turns it back", () => {
  const stage = open(() => (chosenQuantity.value = { paper: 2 }));
  for (const text of ["", "0", "6", "1.5", "two"]) {
    typeInto(field(stage, "Contracts"), text);
    stage.frame();
    expect([text, reason.value, stage.key("Buy").disabled]).toEqual([text, "Contracts: a number from 1 to 5.", true]);
  }

  stage.frame(() => field(stage, "Contracts").blur());

  expect(field(stage, "Contracts").value).toBe("2");
  expect(reason.value).toBe("");
  expect(stage.key("Buy").disabled).toBe(false);
});

test("the arrow keys count contracts too", () => {
  const stage = open();

  strike(field(stage, "Contracts"), "ArrowUp");
  expect(chosenQuantity.value).toEqual({ paper: 2 });
  strike(field(stage, "Contracts"), "ArrowDown");
  strike(field(stage, "Contracts"), "ArrowDown");

  expect(chosenQuantity.value).toEqual({ paper: 1 });
});

test("contracts chosen on the paper account do not count on the real one: that starts with the number of its own file", () => {
  const stage = open();
  typeInto(field(stage, "Contracts"), "4");

  stage.frame(() => (trade.value = { ...EMPTY_TRADE, account: "real", limits: { ...EMPTY_TRADE.limits, maxContracts: 2 } }));
  expect(field(stage, "Contracts").value).toBe("1");

  stage.frame(() => (trade.value = EMPTY_TRADE));
  expect(field(stage, "Contracts").value).toBe("4");
});

test("a wrong number is forgotten together with the panel", () => {
  const stage = open();
  typeInto(field(stage, "Contracts"), "99");
  stage.frame();
  expect(reason.value).not.toBe("");

  stage.remove();
  stage.frame();

  expect(reason.value).toBe("");
});

// --- the exit rule ---

test("the server's rule counts until the trader chooses one", () => {
  const stage = open();
  expect([isPressed(stage, "Swing"), isPressed(stage, "Bar"), isPressed(stage, "20 ticks")]).toEqual([true, false, false]);
  expect([isPressed(stage, "1R"), isPressed(stage, "2R"), isPressed(stage, "None")]).toEqual([false, true, false]);

  press(stage, "Bar");
  expect(chosenRule.value).toEqual({ mode: "bar", ticks: {}, r: 2 });
  press(stage, "3R");
  expect(chosenRule.value).toEqual({ mode: "bar", ticks: {}, r: 3 });
  press(stage, "None");

  expect(chosenRule.value).toEqual({ mode: "bar", ticks: {}, r: 0 });
  expect([isPressed(stage, "Bar"), isPressed(stage, "None"), isPressed(stage, "3R")]).toEqual([true, true, false]);
});

test("every index starts with a distance of its own", () => {
  const stage = open();

  stage.frame(() => (market.value = NASDAQ));

  expect([isPressed(stage, "Swing"), isPressed(stage, "80 ticks"), isPressed(stage, "2R")]).toEqual([true, false, true]);
});

test("a target from the configuration gets a key of its own, which stays when another one is chosen", () => {
  const limits = { ...EMPTY_TRADE.limits, symbols: { MES: { maxChaseTicks: 4, rule: { ...RULE, r: 1.5 } } } };
  const stage = open(() => (trade.value = { ...EMPTY_TRADE, limits }));
  const names = (): readonly (string | null)[] => stage.all('[aria-label="Target"] > button').map((key) => key.textContent);
  expect(isPressed(stage, "1.5R")).toBe(true);
  expect(names()).toEqual(["1R", "2R", "3R", "None", "1.5R"]);

  press(stage, "2R");

  expect(names()).toEqual(["1R", "2R", "3R", "None", "1.5R"]);
});

test("a target that was chosen before the configuration changed is still shown", () => {
  const stage = open(() => (chosenRule.value = { mode: "swing", ticks: { ES: 20 }, r: 1.5 }));

  expect(isPressed(stage, "1.5R")).toBe(true);
});

test("the first press on the distance chooses it, the second one opens a field for the number", async () => {
  const stage = open();
  expect(stage.key("20 ticks").title).toBe("A fixed distance from the entry, also for Swing and Bar where the bars are too near");
  press(stage, "20 ticks");
  expect(stage.key("20 ticks").title).toBe("Press again to change the distance");
  expect(chosenRule.value).toEqual({ mode: "ticks", ticks: {}, r: 2 });
  expect(stage.all('input[aria-label="Distance of the stop in ticks"]')).toHaveLength(0);

  press(stage, "20 ticks");
  await stage.pass(0);
  const distance = field(stage, "Distance of the stop in ticks");
  expect(document.activeElement).toBe(distance);
  typeInto(distance, "12");
  expect(chosenRule.value?.ticks).toEqual({ ES: 12 });
  stage.frame(() => void strike(distance, "Enter"));
  await stage.pass(0);

  expect(isPressed(stage, "12 ticks")).toBe(true);
  expect(document.activeElement).toBe(stage.key("12 ticks"));
});

test("the distance goes from 1 to 1000 ticks, with the arrow keys too", () => {
  const stage = open(() => (chosenRule.value = { mode: "ticks", ticks: { ES: 20 }, r: 2 }));
  press(stage, "20 ticks");
  const distance = field(stage, "Distance of the stop in ticks");

  strike(distance, "ArrowUp");
  expect(chosenRule.value?.ticks).toEqual({ ES: 21 });

  for (const [text, counts] of [["1", 1], ["1000", 1000], ["1001", 1000], ["0", 1000]] as const) {
    typeInto(distance, text);
    expect([text, chosenRule.value?.ticks]).toEqual([text, { ES: counts }]);
  }
});

test("a typed distance counts for the index on the charts, the kind of stop and the target for all", () => {
  const stage = open(() => (chosenRule.value = { mode: "ticks", ticks: { ES: 12 }, r: 2 }));
  const chart = market.value;
  stage.frame(() => (market.value = NASDAQ));
  expect(isPressed(stage, "80 ticks")).toBe(true);

  press(stage, "80 ticks");
  typeInto(field(stage, "Distance of the stop in ticks"), "40");
  press(stage, "3R");
  stage.frame(() => (market.value = chart));

  expect([isPressed(stage, "12 ticks"), isPressed(stage, "3R")]).toEqual([true, true]);
  expect(chosenRule.value).toEqual({ mode: "ticks", ticks: { ES: 12, NQ: 40 }, r: 3 });
});

test("the field for the distance closes when another index comes: what was in it is no distance of the new one", () => {
  const stage = open(() => (chosenRule.value = { mode: "ticks", ticks: {}, r: 2 }));
  press(stage, "20 ticks");
  typeInto(field(stage, "Distance of the stop in ticks"), "0");
  stage.frame();
  expect(reason.value).not.toBe("");

  stage.frame(() => (market.value = NASDAQ));

  expect(isPressed(stage, "80 ticks")).toBe(true);
  expect(stage.all('input[aria-label="Distance of the stop in ticks"]')).toHaveLength(0);
  stage.frame();
  expect(reason.value).toBe("");
});

test("the ticket never takes the focus by itself: not when it appears, nor when its field is left for another one", async () => {
  const stage = open(() => (chosenRule.value = { mode: "ticks", ticks: { ES: 20 }, r: 2 }));
  expect(document.activeElement).toBe(document.body);

  press(stage, "20 ticks");
  stage.frame(() => field(stage, "Contracts").focus());
  await stage.pass(0);

  expect(document.activeElement).toBe(field(stage, "Contracts"));
});

test("a wrong distance keeps entries away; leaving turns it back and closes the field", () => {
  const stage = open(() => (chosenRule.value = { mode: "ticks", ticks: { ES: 20 }, r: 2 }));
  press(stage, "20 ticks");
  typeInto(field(stage, "Distance of the stop in ticks"), "0");
  stage.frame();
  expect(reason.value).toBe("Stop: a distance from 1 to 1000 ticks.");

  stage.frame(() => field(stage, "Distance of the stop in ticks").blur());
  stage.frame();

  expect(reason.value).toBe("");
  expect(chosenRule.value?.ticks).toEqual({ ES: 20 });
  expect(isPressed(stage, "20 ticks")).toBe(true);
});

// --- at market ---

test("the market keys say what they do to a position", () => {
  const stage = open(() => (trade.value = longTrade()));

  expect(stage.key("Add").textContent).toBe("Add6910.25");
  expect(stage.key("Exit").textContent).toBe("Exit6910.00");
});
