/** The panel or a part of it on a page whose frames come when a test asks for them, with presses as Chrome reports them. */

import type { ComponentChild } from "preact";
import { onTestFinished, vi } from "vitest";
import { live } from "../../src/data/live.ts";
import { SessionIndex } from "../../src/data/sessions.ts";
import type { Bar } from "../../src/data/types.ts";
import { paintWithFrames } from "../../src/panel/painted.ts";
import { isPriceTicketOpen } from "../../src/settings.ts";
import { draftPair, draftPrice, preview, status } from "../../src/state.ts";
import { type FakeServer, openPage } from "../fake_page.ts";
import { react, show, type Shown } from "../ui/render.ts";

/** The bars behind the prices of the fake page: the last final one and the running one. */
export const BARS: readonly Bar[] = [
  { time: 3000, open: 27634, high: 27647, low: 27632, close: 27645 },
  { time: 3300, open: 27645, high: 27647, low: 27632, close: 27640 },
];
const IN_THE_RUNNING_BAR = 3400;

export interface Stage extends Shown {
  readonly server: FakeServer;
  /** Makes the change and paints the next frame. */
  frame(change?: () => void): void;
  /** Lets time pass, with its frames and timers. */
  pass(ms: number): Promise<void>;
  /** The key with this name: that of an entry, else the one for screen readers, else its text. */
  key(name: string): HTMLButtonElement;
}

/** Connected, flat, MES on the chart, the market open. `prepare` changes that before the content is put on the page. */
export function openStage(content: ComponentChild, prepare: () => void = () => {}): Stage {
  vi.useFakeTimers();
  const server = openPage();
  server.now = IN_THE_RUNNING_BAR;
  status.value = { t: "status", feed: "ready", reason: "", markets: { MES: { isOpen: true, until: 90_000, isStale: false } } };
  live.sessions.value = new SessionIndex([]);
  live.store.reset(BARS, false);
  draftPrice.value = null;
  draftPair.value = null;
  preview.value = null;
  isPriceTicketOpen.value = false;
  prepare();
  const stopFrames = paintWithFrames();
  const page = show(content);
  const pass = (ms: number): Promise<void> => vi.advanceTimersByTimeAsync(ms).then(() => react(() => {}));
  onTestFinished(() => {
    page.remove();
    stopFrames();
    vi.useRealTimers();
  });
  react(() => void vi.advanceTimersByTime(1000)); // what is on the page has been there for a while
  return {
    ...page,
    server,
    frame(change = () => {}) {
      react(change);
      react(() => void vi.advanceTimersToNextFrame());
    },
    pass,
    key: (name) => keyIn(page.root, name),
  };
}

export function keyIn(root: ParentNode, name: string): HTMLButtonElement {
  const keys = [...root.querySelectorAll("button")];
  const found = keys.find((key) => nameOf(key) === name);
  if (found === undefined) throw new Error(`no key "${name}", only: ${keys.map(nameOf).join(", ")}`);
  return found;
}

function nameOf(key: HTMLElement): string {
  return key.querySelector(".order-key-name")?.textContent ?? key.getAttribute("aria-label") ?? key.textContent ?? "";
}

// --- presses, in the order in which Chrome tells of them ---

const pointer = { bubbles: true, cancelable: true, pointerType: "mouse", button: 0 } as const;

export function pointAt(key: Element, pointerType = "mouse"): void {
  react(() => void key.dispatchEvent(new PointerEvent("pointerenter", { ...pointer, bubbles: false, pointerType })));
}

export function leave(key: Element, pointerType = "mouse"): void {
  react(() => void key.dispatchEvent(new PointerEvent("pointerleave", { ...pointer, bubbles: false, pointerType })));
}

/** The pointer goes down. Returns whether the key would take the focus. */
export function pressDown(key: Element, button = 0): boolean {
  let takesFocus = false;
  react(() => {
    key.dispatchEvent(new PointerEvent("pointerdown", { ...pointer, button }));
    takesFocus = key.dispatchEvent(new MouseEvent("mousedown", { ...pointer, button }));
  });
  return takesFocus;
}

/** The pointer is released over the key. A key that is off at this moment is not clicked. */
export function release(key: HTMLButtonElement): void {
  react(() => {
    key.dispatchEvent(new PointerEvent("pointerup", pointer));
    if (!key.disabled) key.dispatchEvent(new MouseEvent("click", { ...pointer, detail: 1 }));
  });
}

export function click(key: HTMLButtonElement): void {
  pressDown(key);
  release(key);
}

/** A finger: the pointer leaves the key before the click comes. */
export function tap(key: HTMLButtonElement): void {
  react(() => {
    for (const name of ["pointerenter", "pointerdown", "pointerup", "pointerleave"]) {
      key.dispatchEvent(new PointerEvent(name, { ...pointer, pointerType: "touch" }));
    }
    key.dispatchEvent(new MouseEvent("mousedown", pointer));
    if (!key.disabled) key.dispatchEvent(new MouseEvent("click", { ...pointer, detail: 1 }));
  });
}

/** Enter clicks when it goes down, and again with every repetition while it is held. */
export function pressEnter(key: HTMLButtonElement, repeat = false): void {
  react(() => {
    const isAllowed = key.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true, repeat }));
    if (isAllowed && !key.disabled) key.dispatchEvent(new MouseEvent("click", { ...pointer, detail: 0 }));
  });
}

export function spaceDown(key: HTMLButtonElement): void {
  react(() => void key.dispatchEvent(new KeyboardEvent("keydown", { key: " ", bubbles: true, cancelable: true })));
}

/** The space bar clicks when it is let go. */
export function spaceUp(key: HTMLButtonElement): void {
  react(() => {
    key.dispatchEvent(new KeyboardEvent("keyup", { key: " ", bubbles: true, cancelable: true }));
    if (!key.disabled) key.dispatchEvent(new MouseEvent("click", { ...pointer, detail: 0 }));
  });
}

// --- typing ---

export function typeInto(field: HTMLInputElement, text: string): void {
  react(() => {
    field.focus();
    field.value = text;
    field.dispatchEvent(new InputEvent("input", { bubbles: true }));
  });
}

/** Presses a key in a field. Returns whether the browser would go on with what the key usually does. */
export function strike(field: HTMLElement, key: string, shiftKey = false): boolean {
  let isAllowed = true;
  react(() => {
    isAllowed = field.dispatchEvent(new KeyboardEvent("keydown", { key, shiftKey, bubbles: true, cancelable: true }));
  });
  return isAllowed;
}
