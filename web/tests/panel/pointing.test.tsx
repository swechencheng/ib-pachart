// @vitest-environment happy-dom
import { signal } from "@preact/signals";
import type { JSX } from "preact";
import { expect, test, vi } from "vitest";
import { followPointer, usePointing } from "../../src/panel/pointing.ts";
import { type Preview, preview } from "../../src/state.ts";
import { react } from "../ui/render.ts";
import { leave, openStage, pointAt, type Stage } from "./stage.ts";

const BUY: Preview = { side: 1, entry: 27648, stop: 27631, target: 27682, quantity: 1, isReversing: false };
const SELL: Preview = { side: -1, entry: 27631, stop: 27648, target: 27597, quantity: 1, isReversing: false };
const buy = signal<Preview | null>(BUY);
const sell = signal<Preview | null>(SELL);
const isBuyThere = signal(true);

function Key({ of, name }: { readonly of: typeof buy; readonly name: string }): JSX.Element {
  const { forget, handlers } = usePointing(of);
  return (
    <button type="button" onClick={forget} {...handlers}>
      {name}
    </button>
  );
}
function Keys(): JSX.Element {
  return (
    <>
      {isBuyThere.value && <Key of={buy} name="buy" />}
      <Key of={sell} name="sell" />
    </>
  );
}

function open(): { stage: Stage; stop: () => void } {
  [buy.value, sell.value, isBuyThere.value] = [BUY, SELL, true];
  const stage = openStage(<Keys />);
  return { stage, stop: followPointer() };
}
/** Whether the browser would show a ring, as it does for the keyboard and not for the mouse. */
function focus(key: HTMLElement, isByKeyboard = true): void {
  vi.spyOn(key, "matches").mockImplementation((selector) => selector === ":focus-visible" && isByKeyboard);
  react(() => key.focus());
}

test("the pointer on a key shows its lines, and they follow the prices", () => {
  const { stage, stop } = open();

  pointAt(stage.key("buy"));
  expect(preview.value).toEqual(BUY);

  react(() => (buy.value = { ...BUY, entry: 27650 }));
  expect(preview.value).toEqual({ ...BUY, entry: 27650 });

  leave(stage.key("buy"));
  expect(preview.value).toBeNull();
  stop();
});

test("from one key to the next", () => {
  const { stage, stop } = open();
  pointAt(stage.key("buy"));

  leave(stage.key("buy"));
  pointAt(stage.key("sell"));

  expect(preview.value).toEqual(SELL);
  stop();
});

test("a key that goes off under the pointer shows nothing, and again when it is back on", () => {
  const { stage, stop } = open();
  pointAt(stage.key("buy"));

  react(() => (buy.value = null));
  expect(preview.value).toBeNull();

  react(() => (buy.value = BUY));
  expect(preview.value).toEqual(BUY);
  stop();
});

test("a key that disappears under the pointer takes its lines with it", () => {
  const { stage, stop } = open();
  pointAt(stage.key("buy"));

  react(() => (isBuyThere.value = false));

  expect(preview.value).toBeNull();
  stop();
});

test("after the press there is nothing left to show, until the pointer comes back", () => {
  const { stage, stop } = open();
  pointAt(stage.key("buy"));

  react(() => stage.key("buy").click());
  expect(preview.value).toBeNull();

  leave(stage.key("buy"));
  pointAt(stage.key("buy"));
  expect(preview.value).toEqual(BUY);
  stop();
});

test("the same after a press with the keyboard, although the key keeps the focus", () => {
  const { stage, stop } = open();
  focus(stage.key("buy"));

  react(() => stage.key("buy").click());

  expect(preview.value).toBeNull();
  stop();
});

test("a finger does not point: it only taps", () => {
  const { stage, stop } = open();

  pointAt(stage.key("buy"), "touch");

  expect(preview.value).toBeNull();
  stop();
});

test("the focus of the keyboard shows them too, that of the mouse does not", () => {
  const { stage, stop } = open();
  focus(stage.key("buy"));
  expect(preview.value).toEqual(BUY);

  focus(stage.key("sell"), false);
  expect(preview.value).toBeNull();
  stop();
});

test("the pointer counts more than the focus, and gives the lines back when it leaves", () => {
  const { stage, stop } = open();
  focus(stage.key("buy"));

  pointAt(stage.key("sell"));
  expect(preview.value).toEqual(SELL);

  leave(stage.key("sell"));
  expect(preview.value).toEqual(BUY);
  stop();
});

test("when the panel goes away the lines go too", () => {
  const { stage, stop } = open();
  pointAt(stage.key("buy"));

  stop();
  expect(preview.value).toBeNull();

  pointAt(stage.key("sell"));
  expect(preview.value).toBeNull();
});
