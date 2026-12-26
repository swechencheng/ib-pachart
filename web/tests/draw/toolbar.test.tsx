// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ToolBar } from "../../src/draw/toolbar.tsx";
import { TOOLS } from "../../src/draw/tools.ts";
import { activeTool } from "../../src/state.ts";
import { react, show, type Shown } from "../ui/render.ts";
import { type Desk, openDesk } from "./bars.ts";
import { line } from "./samples.ts";

let desk: Desk;
let page: Shown;

beforeEach(() => {
  vi.spyOn(navigator, "userAgent", "get").mockReturnValue("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)");
  desk = openDesk();
  page = show(<ToolBar {...desk} />);
});

afterEach(() => {
  page.remove();
  desk.layer.dispose();
  vi.restoreAllMocks();
});

const key = (name: string): HTMLButtonElement => page.get<HTMLButtonElement>(`button[aria-label="${name}"]`);
const press = (name: string): void => react(() => key(name).click());
const isPressed = (name: string): boolean => key(name).getAttribute("aria-pressed") === "true";

test("every tool has a key that says its name and its shortcut", () => {
  const names = page.all("button").map((button) => button.getAttribute("aria-label"));

  expect(names).toEqual([...TOOLS.map(({ name }) => name), "Delete all drawings"]);
  expect(key("Trend line").title).toBe("Trend line (⌥T)");
  expect(key("Rectangle").title).toBe("Rectangle (⌥⇧R)");
  for (const button of page.all("button")) expect(button.querySelector("svg path")?.getAttribute("d")).toMatch(/^M/);
});

test("a press takes the tool, and the bar is not quiet as long as it is in use", () => {
  expect(page.get(".tools").dataset["active"]).toBe("false");

  press("Fib levels");

  expect(activeTool.value).toBe("fib-retracement");
  expect(isPressed("Fib levels")).toBe(true);
  expect(isPressed("Ray")).toBe(false);
  expect(page.get(".tools").dataset["active"]).toBe("true");
});

test("a second press puts the tool away, a press on another key changes it", () => {
  press("Ray");
  press("Arrow");
  expect(activeTool.value).toBe("arrow");

  press("Arrow");
  expect(activeTool.value).toBeNull();
  expect(isPressed("Arrow")).toBe(false);
});

test("everything can be deleted when there is something", () => {
  expect(key("Delete all drawings").disabled).toBe(true);

  react(() => desk.book.record([line("one"), line("two")]));
  expect(key("Delete all drawings").disabled).toBe(false);

  press("Delete all drawings");
  expect(desk.book.drawings.value).toEqual([]);
});

test("a press with the mouse leaves the keyboard to the page", () => {
  const field = document.createElement("input");
  page.root.append(field);
  field.focus();

  const isFree = key("Ray").dispatchEvent(new MouseEvent("mousedown", { bubbles: true, cancelable: true }));

  expect(isFree).toBe(false); // the key does not take the focus
  expect(document.activeElement).not.toBe(field);
});
