// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { keepAwake } from "../../src/ui/wake.ts";
import { setVisible } from "../net/fake_socket.ts";

/** What the browser gives out; the screen may go dark after `release`. */
class FakeLock extends EventTarget {
  released = false;
  release(): Promise<void> {
    this.released = true;
    this.dispatchEvent(new Event("release"));
    return Promise.resolve();
  }
}

let locks: FakeLock[];
let isAllowed: boolean;
let stop: () => void;

beforeEach(() => {
  locks = [];
  isAllowed = true;
  const request = (): Promise<FakeLock> => {
    if (!isAllowed) return Promise.reject(new DOMException("a tap is needed", "NotAllowedError"));
    locks.push(new FakeLock());
    return Promise.resolve(locks[locks.length - 1] ?? new FakeLock());
  };
  vi.stubGlobal("navigator", { wakeLock: { request } });
});

afterEach(() => {
  stop();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const settle = async (): Promise<void> => {
  for (let turn = 0; turn < 5; turn += 1) await Promise.resolve();
};
const tap = async (): Promise<void> => {
  window.dispatchEvent(new PointerEvent("pointerdown"));
  await settle();
};
const held = (): number => locks.filter((lock) => !lock.released).length;

test("the screen stays on from the start where the browser allows it", async () => {
  stop = keepAwake();
  await settle();

  expect(held()).toBe(1);
});

test("a phone that wants a tap first gets asked again with the next one, and only until it agrees", async () => {
  isAllowed = false;
  stop = keepAwake();
  await settle();
  await tap();
  expect(held()).toBe(0);

  isAllowed = true;
  await tap();
  expect(held()).toBe(1);

  await tap();
  expect(locks).toHaveLength(1);
});

test("the browser lets go when the page is hidden; back on the screen the page asks again", async () => {
  stop = keepAwake();
  await settle();
  await locks[0]?.release();
  setVisible(false);
  await settle();
  expect(held()).toBe(0);

  setVisible(true);
  await settle();

  expect(held()).toBe(1);
});

test("two taps while the browser is still thinking ask once", async () => {
  stop = keepAwake();
  window.dispatchEvent(new PointerEvent("pointerdown"));
  window.dispatchEvent(new PointerEvent("pointerdown"));
  await settle();

  expect(locks).toHaveLength(1);
});

test("a browser without this ability is left alone", async () => {
  vi.stubGlobal("navigator", {});
  const errors = vi.spyOn(console, "error");

  stop = keepAwake();
  await tap();

  expect(errors).not.toHaveBeenCalled();
});

test("stopped, the screen may go dark, also when the browser agrees too late", async () => {
  stop = keepAwake();
  stop();
  await settle();
  expect(held()).toBe(0);

  stop = keepAwake();
  await settle();
  stop();
  await tap();
  expect(held()).toBe(0);
});
