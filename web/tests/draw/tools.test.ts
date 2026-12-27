// @vitest-environment happy-dom
import { expect, test } from "vitest";
import { keyText, TOOLS, toolForKey } from "../../src/draw/tools.ts";

const press = (init: KeyboardEventInit): KeyboardEvent => new KeyboardEvent("keydown", init);

test.each([
  ["KeyT", false, "trend-line"],
  ["KeyY", false, "ray"],
  ["KeyH", false, "horizontal-line"],
  ["KeyJ", false, "horizontal-ray"],
  ["KeyP", false, "parallel-channel"],
  ["KeyF", false, "fib-retracement"],
  ["KeyL", false, "long-position"],
  ["KeyS", false, "short-position"],
  ["KeyD", false, "date-and-price-range"],
  ["KeyA", false, "arrow"],
  ["KeyX", false, "text"],
  ["KeyR", true, "rectangle"],
])("Alt with %s (Shift: %s) means %s", (code, shiftKey, kind) => {
  expect(toolForKey(press({ code, shiftKey, altKey: true }))?.kind).toBe(kind);
});

test("the place of the key counts, not the character macOS makes of it", () => {
  expect(toolForKey(press({ code: "KeyT", key: "†", altKey: true }))?.kind).toBe("trend-line");
  expect(toolForKey(press({ code: "KeyL", key: "@", altKey: true }))?.kind).toBe("long-position");
});

test.each([
  ["without Alt", { code: "KeyT" }],
  ["with Shift, when the tool has none", { code: "KeyT", altKey: true, shiftKey: true }],
  ["without Shift, when the tool has one", { code: "KeyR", altKey: true }],
  ["with Cmd", { code: "KeyT", altKey: true, metaKey: true }],
  ["with Ctrl, which is AltGr on Windows", { code: "KeyL", altKey: true, ctrlKey: true }],
  ["for a key without a tool", { code: "KeyQ", altKey: true }],
])("a key starts no tool %s", (_why, init) => {
  expect(toolForKey(press(init))).toBeNull();
});

test("every tool has a name, and no two share a key", () => {
  const keys = TOOLS.map((tool) => `${tool.code} ${tool.isShifted}`);

  expect(new Set(keys).size).toBe(TOOLS.length);
  expect(TOOLS.every((tool) => tool.name !== "")).toBe(true);
});

test("the keys are written as the computer of the trader writes them", () => {
  expect(keyText({ code: "KeyT", isShifted: false }, true)).toBe("⌥T");
  expect(keyText({ code: "KeyR", isShifted: true }, true)).toBe("⌥⇧R");
  expect(keyText({ code: "KeyR", isShifted: true }, false)).toBe("Alt+Shift+R");
});
