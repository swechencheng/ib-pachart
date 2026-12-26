// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Commands } from "../../src/draw/commands.ts";
import { drawingKeys } from "../../src/draw/keys.ts";
import { addKeyHandler, KeyOrder, listenToKeys } from "../../src/keys.ts";
import { question } from "../../src/state.ts";

const commands = {
  toggleTool: vi.fn(),
  undo: vi.fn(),
  redo: vi.fn(),
  removeSelected: vi.fn(() => true),
  removeAll: vi.fn(),
  duplicateSelected: vi.fn(),
  setLook: vi.fn(),
  toggleLock: vi.fn(),
  escape: vi.fn(() => true),
} satisfies Commands;

let stop: readonly (() => void)[] = [];

beforeEach(() => {
  vi.clearAllMocks();
  stop = [addKeyHandler(KeyOrder.drawings, drawingKeys(commands)), listenToKeys(window)];
});

afterEach(() => {
  for (const off of stop) off();
  question.value = null;
});

/** True when the page used the key up. */
function key(init: KeyboardEventInit, target: EventTarget = document.body): boolean {
  return !target.dispatchEvent(new KeyboardEvent("keydown", { bubbles: true, cancelable: true, ...init }));
}

test("a key with option starts its tool, whatever character a Mac makes of it", () => {
  expect(key({ code: "KeyT", key: "\u2020", altKey: true })).toBe(true);
  expect(key({ code: "KeyR", key: "\u2030", altKey: true, shiftKey: true })).toBe(true);

  expect(commands.toggleTool.mock.calls).toEqual([["trend-line"], ["rectangle"]]);
});

test("a key that is held down starts its tool once", () => {
  key({ code: "KeyT", key: "\u2020", altKey: true });

  expect(key({ code: "KeyT", key: "\u2020", altKey: true, repeat: true })).toBe(true);
  expect(commands.toggleTool).toHaveBeenCalledOnce();
});

test.each([
  [{ metaKey: true }, "undo"],
  [{ ctrlKey: true }, "undo"],
  [{ metaKey: true, shiftKey: true }, "redo"],
  [{ ctrlKey: true, shiftKey: true }, "redo"],
] as const)("%j and Z: %s", (modifiers, command) => {
  expect(key({ code: "KeyY", key: "shiftKey" in modifiers ? "Z" : "z", ...modifiers })).toBe(true);

  expect(commands[command]).toHaveBeenCalledOnce();
});

test.each(["Delete", "Backspace"])("%s removes the selection", (name) => {
  expect(key({ key: name })).toBe(true);
  expect(commands.removeSelected).toHaveBeenCalledOnce();
});

test("a key that found nothing to do is left to others", () => {
  commands.escape.mockReturnValueOnce(false);
  commands.removeSelected.mockReturnValueOnce(false);

  expect(key({ key: "Escape" })).toBe(false);
  expect(key({ key: "Backspace" })).toBe(false);
});

test("keys of the browser and plain letters stay what they are", () => {
  for (const init of [
    { code: "KeyT", key: "t" },
    { code: "KeyT", key: "t", metaKey: true },
    { key: "Backspace", metaKey: true },
    { key: "Delete", shiftKey: true, ctrlKey: true },
    { code: "KeyZ", key: "\u03a9", altKey: true, metaKey: true },
    { code: "KeyQ", key: "\u0153", altKey: true },
  ])
    expect(key(init), JSON.stringify(init)).toBe(false);

  for (const command of Object.values(commands)) expect(command).not.toHaveBeenCalled();
});

test("while a dialog asks something its keys do not reach the drawings", () => {
  question.value = { title: "", text: "", yes: "", isHeld: false, answer: () => undefined };

  expect(key({ key: "Escape" })).toBe(false);
  expect(commands.escape).not.toHaveBeenCalled();
});

test("nothing happens while the trader types", () => {
  const field = document.body.appendChild(document.createElement("textarea"));

  expect(key({ key: "Backspace" }, field)).toBe(false);
  expect(commands.removeSelected).not.toHaveBeenCalled();
});
