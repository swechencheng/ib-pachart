// @vitest-environment happy-dom
import { signal } from "@preact/signals";
import { render } from "preact";
import { act } from "preact/test-utils";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { Chips, moveChips } from "../../src/orders/chips.tsx";
import type { Place, Places } from "../../src/orders/layout.ts";
import type { ChipKey, Row } from "../../src/orders/rows.ts";
import type { AccountKind } from "../../src/protocol.ts";
import { market, toasts, trade } from "../../src/state.ts";
import { EMPTY_TRADE, NASDAQ } from "../fake_page.ts";
import { row, stroke } from "./build.ts";

const rows = signal<readonly Row[]>([]);
let layer: HTMLElement;
let pressed: string[];

beforeEach(() => {
  pressed = [];
  market.value = null;
  layer = document.createElement("div");
  document.body.replaceChildren(layer);
  show([]);
  act(() => render(<Chips rows={rows} />, layer));
});

afterEach(() => void vi.useRealTimers());

const show = (next: readonly Row[]): void => void act(() => void (rows.value = next));
const activate = (account: AccountKind): void => void act(() => void (trade.value = { ...EMPTY_TRADE, account }));
const chipOf = (key: string): HTMLElement => {
  const chip = layer.querySelector<HTMLElement>(`[data-row="${key}"]`);
  if (chip === null) throw new Error(`no chip ${key}`);
  return chip;
};
const buttons = (): readonly HTMLButtonElement[] => [...layer.querySelectorAll("button")];
const button = (index = 0): HTMLButtonElement => {
  const found = buttons()[index];
  if (found === undefined) throw new Error("no such key");
  return found;
};
const click = (detail: number): void => {
  if (detail > 0) button().dispatchEvent(new PointerEvent("pointerdown", { bubbles: true }));
  button().dispatchEvent(new MouseEvent("click", { bubbles: true, detail }));
};
const chipKey = (text: string, values: Partial<ChipKey> = {}): ChipKey => ({
  text,
  title: `${text} it`,
  look: "plain",
  obstacle: "",
  press: () => void pressed.push(text),
  ...values,
});
const place = (values: Partial<Place> = {}): Place => ({ lineY: 344, y: 356, side: 1, edge: null, isApart: false, isAboveLast: false, ...values });

describe("a chip", () => {
  test("says what the line is, at which price and what it is worth", () => {
    show([row()]);

    expect(chipOf("stop-12").textContent).toBe("Stop 26903.50\u2212$47.50");
    expect(chipOf("stop-12").dataset).toMatchObject({ tone: "stop", state: "calm", kind: "order" });
    expect(chipOf("stop-12").getAttribute("aria-label")).toBe("Stop 2");
  });

  test("shows the reason when something is wrong as a hint", () => {
    show([row({ hint: "The stop must stay below the market." }), row({ key: "calm" })]);

    expect(chipOf("stop-12").title).toBe("The stop must stay below the market.");
    expect(chipOf("calm").hasAttribute("title")).toBe(false);
  });

  test("begins the texts of the server with a capital, those on its keys as well", () => {
    show([row({ hint: "the broker did not confirm the change", keys: [chipKey("Buy", { obstacle: "the loss of today is $510.00" })] })]);

    expect([chipOf("stop-12").title, button().title]).toEqual(["The broker did not confirm the change", "The loss of today is $510.00"]);
  });

  test("looks like its line: the stop of an entry that waits can lie at the same price as that of the position", () => {
    show([row(), row({ key: "stop-3", strokes: [stroke(27614, { dash: "dashed", isThin: true }), stroke(27620, { dash: "dotted" })] })]);

    expect(["stop-12", "stop-3"].map((key) => chipOf(key).dataset["dash"])).toEqual(["solid", "dashed"]);
  });

  test("follows the market in one text only", () => {
    const amount = signal("+$17.50");
    show([row({ key: "position", kind: "position", tone: "position", amount })]);
    const [chip, name] = [chipOf("position"), chipOf("position").firstChild];

    act(() => void (amount.value = "\u2212$7.50"));

    expect(chipOf("position")).toBe(chip);
    expect(chip.firstChild).toBe(name);
    expect(chip.textContent).toContain("\u2212$7.50");
  });

  test("colours the running result of the position, not the amounts of the orders", () => {
    const amount = signal("+$17.50");
    show([row(), row({ key: "position", kind: "position", tone: "position", amount })]);
    const classOf = (key: string): string => [...chipOf(key).querySelectorAll("span")].at(-1)?.className ?? "";

    expect(classOf("position")).toContain("gain");
    expect(classOf("stop-12")).not.toMatch(/gain|loss/);
    act(() => void (amount.value = "\u2212$7.50"));
    expect(classOf("position")).toContain("loss");
    act(() => void (amount.value = "$0.00"));
    expect(classOf("position")).not.toMatch(/gain|loss/);
  });

  test("stays the same element while its line moves, and so do the others", () => {
    show([row(), row({ key: "target-11", tone: "target" })]);
    const before = [chipOf("stop-12"), chipOf("target-11")];

    show([row({ price: 27620, priceText: "6905.00", state: "hand" }), row({ key: "target-11", tone: "target" })]);

    expect([chipOf("stop-12"), chipOf("target-11")]).toEqual(before);
    expect(chipOf("stop-12").textContent).toContain("6905.00");
  });
});

describe("a key on a chip", () => {
  test("does what it says", () => {
    show([row({ keys: [chipKey("Buy"), chipKey("Sell")] })]);

    button(1).click();

    expect(pressed).toEqual(["Sell"]);
    expect(button().title).toBe("Buy it");
    expect(button().type).toBe("button");
  });

  test("does what it said when it went down", () => {
    show([row({ keys: [chipKey("Buy limit 1")] })]);

    button().dispatchEvent(new PointerEvent("pointerdown", { bubbles: true }));
    show([row({ keys: [chipKey("Buy stop 1")] })]);
    button().dispatchEvent(new MouseEvent("click", { bubbles: true, detail: 1 }));

    expect(pressed).toEqual(["Buy limit 1"]);
  });

  test("that went down on one account sends nothing to the other one, and the trader is told", () => {
    toasts.value = [];
    activate("paper");
    show([row({ keys: [chipKey("Buy limit 1")] })]);

    button().dispatchEvent(new PointerEvent("pointerdown", { bubbles: true }));
    activate("real");
    button().dispatchEvent(new MouseEvent("click", { bubbles: true, detail: 1 }));

    expect(pressed).toEqual([]);
    expect(toasts.value.map(({ text }) => text)).toEqual(["The account has changed. Nothing was sent."]);
  });

  test.each([
    ["mouse", 1],
    ["keyboard", 0],
  ])("does not take a press of the %s that was meant for the account of a moment ago", (_name, detail) => {
    vi.useFakeTimers();
    activate("paper");
    show([row({ keys: [chipKey("Buy limit 1")] })]);
    activate("real");

    vi.advanceTimersByTime(300);
    click(detail);
    expect(pressed).toEqual([]);

    vi.advanceTimersByTime(100);
    click(detail);
    expect(pressed).toEqual(["Buy limit 1"]);
  });

  test("does not take a press that was meant for the same words in another symbol", () => {
    vi.useFakeTimers();
    show([row({ key: "draft", keys: [chipKey("Buy limit 1")] })]);
    act(() => void (market.value = NASDAQ));

    vi.advanceTimersByTime(300);
    click(1);
    expect(pressed).toEqual([]);

    vi.advanceTimersByTime(100);
    click(1);
    expect(pressed).toEqual(["Buy limit 1"]);
  });

  test.each([
    ["mouse", 1],
    ["keyboard", 0],
  ])("does not take a press of the %s that was meant for what it said a moment ago", (_name, detail) => {
    vi.useFakeTimers();
    show([row({ keys: [chipKey("Exit at stop")] })]);
    // The stop of the position has just been hit: the same key would open a new trade now.
    show([row({ keys: [chipKey("Sell stop 1")] })]);

    vi.advanceTimersByTime(300);
    click(detail);
    expect(pressed).toEqual([]);

    vi.advanceTimersByTime(100);
    click(detail);
    expect(pressed).toEqual(["Sell stop 1"]);
  });

  test("takes a press at once when only its price has changed", () => {
    show([row({ keys: [chipKey("Buy limit 1", { title: "Buy limit 1 at 6903.50" })] })]);
    show([row({ keys: [chipKey("Buy limit 1", { title: "Buy limit 1 at 6903.75" })] })]);

    click(1);

    expect(pressed).toEqual(["Buy limit 1"]);
  });

  test("does nothing when it was off as the pointer went down", () => {
    show([row({ keys: [chipKey("Buy limit 1", { obstacle: "The market is closed." })] })]);

    // Chrome tells a key that is off about the pointer, and about the click when it is on by then.
    button().dispatchEvent(new PointerEvent("pointerdown", { bubbles: true }));
    show([row({ keys: [chipKey("Buy limit 1")] })]);
    button().dispatchEvent(new MouseEvent("click", { bubbles: true, detail: 1 }));

    expect(pressed).toEqual([]);
  });

  test("counts a press once: a click without one does nothing", () => {
    show([row({ keys: [chipKey("Buy")] })]);
    click(1);

    button().dispatchEvent(new MouseEvent("click", { bubbles: true, detail: 1 }));

    expect(pressed).toEqual(["Buy"]);
  });

  test("means what it says now when the keyboard presses it, whatever the mouse did before", () => {
    vi.useFakeTimers();
    show([row({ keys: [chipKey("Buy limit 1")] })]);
    button().dispatchEvent(new PointerEvent("pointerdown", { bubbles: true }));
    show([row({ keys: [chipKey("Buy stop 1")] })]);
    vi.advanceTimersByTime(400);

    click(0);

    expect(pressed).toEqual(["Buy stop 1"]);
  });

  test("that is off cannot be pressed and says why", () => {
    show([row({ keys: [chipKey("Buy limit 1", { obstacle: "The market is closed." })] })]);

    button().click();

    expect(pressed).toEqual([]);
    expect(button().disabled).toBe(true);
    expect(button().title).toBe("The market is closed.");
  });

  test("does not take the focus from where the trader types", () => {
    show([row({ keys: [chipKey("Buy")] })]);
    const press = new MouseEvent("mousedown", { bubbles: true, cancelable: true });

    button().dispatchEvent(press);

    expect(press.defaultPrevented).toBe(true);
  });

  test("a cross is read as what it does", () => {
    show([row({ keys: [chipKey("×", { title: "Cancel Stop 2", look: "close", obstacle: "The position is being closed." })] })]);

    expect(button().getAttribute("aria-label")).toBe("Cancel Stop 2");
    expect(button().title).toBe("The position is being closed.");
    expect(button().dataset["look"]).toBe("close");
  });
});

describe("the place of a chip", () => {
  const placed = (values: Partial<Place>): Places => new Map([["stop-12", place(values)]]);
  const top = (key = "stop-12"): string => chipOf(key).style.getPropertyValue("--y");

  test("is written on it, on whole physical pixels", () => {
    show([row()]);

    moveChips(layer, placed({ y: 356.3 }), { height: 22, ratio: 2, strong: null });

    expect(top()).toBe("345.5px");
  });

  test("a chip that has no place cannot be seen", () => {
    show([row(), row({ key: "nowhere" })]);

    moveChips(layer, placed({}), { height: 22, ratio: 1, strong: null });
    expect([chipOf("stop-12").hidden, chipOf("nowhere").hidden]).toEqual([false, true]);

    moveChips(layer, new Map(), { height: 22, ratio: 1, strong: null });
    expect(chipOf("stop-12").hidden).toBe(true);
  });

  test("tells where the line is when it is not visible", () => {
    show([row()]);

    moveChips(layer, placed({ y: 389, edge: "down" }), { height: 22, ratio: 1, strong: null });
    expect(chipOf("stop-12").dataset["edge"]).toBe("down");

    moveChips(layer, placed({ edge: null }), { height: 22, ratio: 1, strong: null });
    expect(chipOf("stop-12").dataset["edge"]).toBeUndefined();
  });

  test("marks the chip whose line is under the pointer", () => {
    show([row(), row({ key: "target-11" })]);
    const places: Places = new Map([["stop-12", place()], ["target-11", place({ y: 100 })]]);

    moveChips(layer, places, { height: 22, ratio: 1, strong: "target-11" });

    expect([chipOf("stop-12").dataset["strong"], chipOf("target-11").dataset["strong"]]).toEqual([undefined, "true"]);
  });

  test("outlives a new text", () => {
    show([row()]);
    moveChips(layer, placed({ edge: "up" }), { height: 22, ratio: 1, strong: "stop-12" });

    show([row({ name: "Stop 1", state: "pending", isPriceShown: true })]);

    expect(top()).toBe("345px");
    expect(chipOf("stop-12").dataset).toMatchObject({ edge: "up", strong: "true", state: "pending" });
  });

  test("nothing is written when nothing has moved", async () => {
    show([row()]);
    moveChips(layer, placed({}), { height: 22, ratio: 1, strong: null });
    const changes: MutationRecord[] = [];
    const observer = new MutationObserver((records) => void changes.push(...records));
    observer.observe(layer, { subtree: true, attributes: true, childList: true });

    moveChips(layer, placed({}), { height: 22, ratio: 1, strong: null });
    await new Promise((resolve) => setTimeout(resolve));

    expect(changes).toEqual([]);
    observer.disconnect();
  });
});
