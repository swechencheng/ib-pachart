// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { notify, toasts } from "../../src/state.ts";
import { Toasts } from "../../src/ui/toasts.tsx";
import { react, show, type Shown } from "./render.ts";

let page: Shown;

beforeEach(() => {
  vi.useFakeTimers();
  toasts.value = [];
  page = show(<Toasts />);
});

afterEach(() => {
  page.remove();
  vi.runAllTimers();
  vi.useRealTimers();
});

/** The pointer sends a click with a count, the keyboard one without. */
function press(item: Element): void {
  react(() => void item.dispatchEvent(new MouseEvent("click", { detail: 1, bubbles: true })));
}

test("messages stand in the order in which they came, each in the colour of its weight", () => {
  react(() => {
    notify("good", "Bought 1 MES at 6908.25");
    notify("bad", "The stop was refused");
  });

  expect(page.all(".toast").map((item) => [item.textContent, item.dataset["level"]])).toEqual([
    ["Bought 1 MES at 6908.25", "good"],
    ["The stop was refused", "bad"],
  ]);
});

test("bad news interrupts a screen reader, good news waits", () => {
  react(() => {
    notify("info", "Moved");
    notify("good", "Filled");
    notify("warn", "Refused");
    notify("bad", "Lost");
  });

  const roles = page.all("[role]").map((item) => `${item.textContent} ${item.getAttribute("role")}`);
  expect(roles).toEqual(["Moved status", "Filled status", "Refused alert", "Lost alert"]);
});

test("a click takes one away, the others stay where they are", () => {
  react(() => {
    notify("info", "first");
    notify("info", "second");
  });
  const second = page.all(".toast")[1];

  react(() => page.get(".toast").click());

  expect(page.all(".toast")).toEqual([second]);
});

test("every message begins with a capital, also a refusal in the words of the server", () => {
  react(() => {
    notify("warn", "the market is closed");
    notify("good", "MES buy at market filled at 6859.00");
  });

  expect(page.all(".toast").map((toast) => toast.textContent)).toEqual([
    "The market is closed",
    "MES buy at market filled at 6859.00",
  ]);
});

test("they leave by themselves", () => {
  react(() => notify("info", "first"));

  react(() => void vi.advanceTimersByTime(60_000));

  expect(page.all(".toast")).toHaveLength(0);
});

test("a message that comes up under the pointer is not taken away unread", () => {
  react(() => notify("bad", "The stop was refused"));
  press(page.get(".toast"));
  expect(page.all(".toast")).toHaveLength(1);

  vi.advanceTimersByTime(400);
  press(page.get(".toast"));

  expect(page.all(".toast")).toHaveLength(0);
});

test("the second click on a message does not reach the order below it, nor does one that is aimed at a message that moves", () => {
  react(() => {
    notify("info", "first");
    notify("info", "second");
  });
  vi.spyOn(page.get(".toasts"), "getBoundingClientRect").mockReturnValue(new DOMRect(900, 600, 300, 80));

  react(() => page.get(".toast").click());

  const cover = document.querySelector<HTMLElement>(".cover");
  expect(["left", "top", "width", "height"].map((side) => cover?.style.getPropertyValue(`--${side}`))).toEqual([
    "900px",
    "600px",
    "300px",
    "80px",
  ]);
  vi.advanceTimersByTime(400);
  expect(document.querySelector(".cover")).toBeNull();
});
