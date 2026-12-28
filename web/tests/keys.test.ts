// @vitest-environment happy-dom
import { afterEach, expect, test } from "vitest";
import { addKeyHandler, KeyOrder, listenToKeys } from "../src/keys.ts";

let cleanUps: (() => void)[] = [];
afterEach(() => {
  for (const cleanUp of cleanUps) cleanUp();
  cleanUps = [];
});

const press = (key: string, target: EventTarget = document.body, repeat = false): KeyboardEvent => {
  const event = new KeyboardEvent("keydown", { key, repeat, bubbles: true, cancelable: true });
  target.dispatchEvent(event);
  return event;
};

test("the first handler that wants a key gets it, a drag before the drawings", () => {
  const heard: string[] = [];
  cleanUps.push(
    listenToKeys(window),
    addKeyHandler(KeyOrder.drawings, () => (heard.push("drawings"), true)),
    addKeyHandler(KeyOrder.drag, (event) => (heard.push("drag"), event.key === "Escape")),
  );

  expect(press("Escape").defaultPrevented).toBe(true);
  expect(press("Delete").defaultPrevented).toBe(true);

  expect(heard).toEqual(["drag", "drag", "drawings"]);
});

test("keys belong to the field while the trader types", () => {
  const heard: string[] = [];
  const field = document.body.appendChild(document.createElement("input"));
  cleanUps.push(
    listenToKeys(window),
    addKeyHandler(KeyOrder.page, (event) => (heard.push(event.key), true)),
    () => field.remove(),
  );

  press("Delete", field);

  expect(heard).toEqual([]);
});

test("while a dialog is open the keys belong to it, wherever the focus is", () => {
  const heard: string[] = [];
  const dialog = document.body.appendChild(document.createElement("dialog"));
  const button = dialog.appendChild(document.createElement("button"));
  cleanUps.push(
    listenToKeys(window),
    addKeyHandler(KeyOrder.page, (event) => (heard.push(event.key), true)),
    () => dialog.remove(),
  );
  dialog.showModal();

  expect(press("Escape", button).defaultPrevented).toBe(false);
  expect(press("Escape").defaultPrevented).toBe(false);
  expect(heard).toEqual([]);

  dialog.close();
  press("Escape");
  expect(heard).toEqual(["Escape"]);
});

test("a handler that was taken away hears nothing", () => {
  const heard: string[] = [];
  cleanUps.push(listenToKeys(window));
  addKeyHandler(KeyOrder.page, (event) => (heard.push(event.key), true))();

  press("a");

  expect(heard).toEqual([]);
});

test("a key that stays down presses a button once, even when the focus has moved to another one meanwhile", () => {
  const button = document.body.appendChild(document.createElement("button"));
  cleanUps.push(listenToKeys(window), () => button.remove());
  const isTakenAway = (key: string, repeat: boolean): boolean => press(key, button, repeat).defaultPrevented;

  expect([isTakenAway("Enter", false), isTakenAway(" ", false)]).toEqual([false, false]);
  expect([isTakenAway("Enter", true), isTakenAway(" ", true)]).toEqual([true, true]);
  expect(isTakenAway("Tab", true)).toBe(false);
});
