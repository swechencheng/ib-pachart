// @vitest-environment happy-dom
import { signal } from "@preact/signals";
import type { JSX } from "preact";
import { expect, test, vi } from "vitest";
import { painted } from "../../src/panel/painted.ts";
import { type Deed, usePress } from "../../src/panel/press.ts";
import { lastPrice, toasts, trade } from "../../src/state.ts";
import { EMPTY_TRADE } from "../fake_page.ts";
import { click, openStage, pressDown, pressEnter, release, spaceDown, spaceUp, type Stage, tap } from "./stage.ts";

/** A key that sends the price it shows, on a page where the test decides when the server answers. */
function openKey(): { stage: Stage; key: HTMLButtonElement; sent: number[]; isOff: { value: boolean }; answer: (isOk?: boolean) => Promise<void> } {
  const sent: number[] = [];
  const isOff = signal(false);
  let waiting: { ok: () => void; fail: (why: Error) => void }[] = [];
  const read = (): Deed | null => {
    const price = painted.lastPrice.peek() ?? 0;
    if (isOff.peek()) return null;
    return () => new Promise<void>((ok, fail) => (sent.push(price), waiting.push({ ok, fail })));
  };
  function Key(): JSX.Element {
    const { isWaiting, handlers } = usePress(read);
    return (
      <button type="button" disabled={isOff} aria-busy={isWaiting} {...handlers}>
        {painted.lastPrice}
      </button>
    );
  }
  const stage = openStage(<Key />);
  return {
    stage,
    key: stage.get("button"),
    sent,
    isOff,
    async answer(isOk = true) {
      for (const { ok, fail } of waiting) {
        if (isOk) ok();
        else fail(new Error("broken"));
      }
      waiting = [];
      await stage.pass(0);
    },
  };
}

const isBusy = (key: HTMLButtonElement): boolean => key.getAttribute("aria-busy") === "true";

test("a click does what the key said when the pointer went down, not what it says when it comes up", () => {
  const { stage, key, sent } = openKey();

  pressDown(key);
  stage.frame(() => (lastPrice.value = 27650));
  expect(key.textContent).toBe("27650");
  release(key);

  expect(sent).toEqual([27640]);
});

test("a price that has arrived but is not painted yet does not count", () => {
  const { key, sent } = openKey();

  lastPrice.value = 27650;
  click(key);

  expect(sent).toEqual([27640]);
});

test("the next press takes the new price", async () => {
  const { stage, key, sent, answer } = openKey();
  click(key);
  await answer();
  await stage.pass(500);

  stage.frame(() => (lastPrice.value = 27650));
  click(key);

  expect(sent).toEqual([27640, 27650]);
});

test("a finger leaves the key before the click comes: it counts all the same", () => {
  const { key, sent } = openKey();

  tap(key);

  expect(sent).toEqual([27640]);
});

test("a press that began while the key was off does nothing when it is let go on a key that is on", () => {
  const { stage, key, sent, isOff } = openKey();
  stage.frame(() => (isOff.value = true));

  pressDown(key);
  stage.frame(() => (isOff.value = false));
  release(key);

  expect(sent).toEqual([]);
});

test("a click without a press before it does nothing", () => {
  const { key, sent } = openKey();

  release(key);

  expect(sent).toEqual([]);
});

test("only the main button of the mouse presses a key", () => {
  const { key, sent } = openKey();

  pressDown(key, 2);
  release(key);

  expect(sent).toEqual([]);
});

test("the mouse does not give the key the focus, or the next space would send again", () => {
  const { key } = openKey();

  expect(pressDown(key)).toBe(false);
});

test("Enter sends once, however long it is held", async () => {
  const { stage, key, sent, answer } = openKey();

  pressEnter(key);
  await answer();
  await stage.pass(600);
  for (let count = 0; count < 30; count += 1) pressEnter(key, true);

  expect(sent).toEqual([27640]);
});

test("the space bar sends what the key said when it went down", () => {
  const { stage, key, sent } = openKey();

  spaceDown(key);
  stage.frame(() => (lastPrice.value = 27650));
  spaceUp(key);

  expect(sent).toEqual([27640]);
});

test("a screen reader clicks without any key", () => {
  const { key, sent } = openKey();

  key.click();

  expect(sent).toEqual([27640]);
});

test("a press the pointer has left does not count for a later click of a screen reader", () => {
  const { stage, key, sent } = openKey();

  pressDown(key);
  stage.frame(() => (lastPrice.value = 27650));
  key.click();

  expect(sent).toEqual([27650]);
});

test("other keys of the keyboard are left alone, also while they are held", () => {
  const { key } = openKey();

  const down = new KeyboardEvent("keydown", { key: "ArrowDown", repeat: true, bubbles: true, cancelable: true });
  key.dispatchEvent(down);

  expect(down.defaultPrevented).toBe(false);
});

// --- once ---

test("a second press does nothing before the answer is there", async () => {
  const { stage, key, sent, answer } = openKey();
  click(key);
  await stage.pass(1000);
  click(key);
  expect(sent).toHaveLength(1);

  await answer();
  click(key);

  expect(sent).toHaveLength(2);
});

test("a double click sends once, however fast the answer is", async () => {
  const { stage, key, sent, answer } = openKey();

  click(key);
  await answer();
  await stage.pass(300);
  click(key);
  expect(sent).toHaveLength(1);

  await stage.pass(200);
  click(key);
  expect(sent).toHaveLength(2);
});

test("a fast answer leaves no trace, a slow one is seen after 150 ms", async () => {
  const { stage, key, answer } = openKey();
  click(key);
  await stage.pass(149);
  expect(isBusy(key)).toBe(false);

  await stage.pass(1);
  expect(isBusy(key)).toBe(true);

  await answer();
  expect(isBusy(key)).toBe(false);
  await stage.pass(1000);

  click(key);
  await answer();
  await stage.pass(400);
  expect(isBusy(key)).toBe(false);
});

test("without an answer the key works again after two seconds, and the late answer does not free a newer press", async () => {
  const { stage, key, sent, answer } = openKey();
  click(key);
  await stage.pass(1999);
  click(key);
  expect(sent).toHaveLength(1);
  await stage.pass(1);
  expect(isBusy(key)).toBe(false);

  click(key);
  expect(sent).toHaveLength(2);
  await stage.pass(200);
  expect(isBusy(key)).toBe(true);
  await stage.pass(1700);
  click(key);
  expect(sent).toHaveLength(2);
  await answer();
});

test("a failure is written down and frees the key", async () => {
  const log = vi.spyOn(console, "error").mockReturnValue();
  const { stage, key, sent, answer } = openKey();

  click(key);
  await answer(false);
  await stage.pass(500);
  click(key);

  expect(log).toHaveBeenCalledTimes(1);
  expect(sent).toHaveLength(2);
  log.mockRestore();
});

test("when the account changes during the press nothing is sent, and the trader is told", () => {
  const { key, sent } = openKey();

  pressDown(key);
  trade.value = { ...EMPTY_TRADE, account: "real" };
  release(key);

  expect(sent).toEqual([]);
  expect(toasts.value.map(({ text }) => text)).toEqual(["The account has changed. Nothing was sent."]);
});
