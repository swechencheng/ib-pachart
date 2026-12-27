// @vitest-environment happy-dom
import { signal } from "@preact/signals";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { askTrader, type Question, question } from "../../src/state.ts";
import { QuestionDialog } from "../../src/ui/question.tsx";
import { react, show, type Shown } from "./render.ts";

const ASKED = { title: "Move the stop further away?", text: "That risks $5.00 more.", yes: "Move the stop", isHeld: false };
let page: Shown;

beforeEach(() => {
  vi.useFakeTimers();
  question.value = null;
  page = show(<QuestionDialog />);
});

afterEach(() => {
  page.remove();
  vi.runAllTimers();
  vi.useRealTimers();
});

function ask(change: Partial<Question> = {}): Promise<boolean> {
  let answer: Promise<boolean> = Promise.resolve(false);
  react(() => (answer = askTrader({ ...ASKED, ...change })));
  return answer;
}
function press(text: string): void {
  const key = page.all("button").find((button) => button.textContent === text);
  if (key === undefined) throw new Error(`no key "${text}"`);
  react(() => key.click());
}
const dialog = (): HTMLDialogElement => page.get<HTMLDialogElement>("dialog");
/** The box of the dialog lies between 100 and 500 pixels; the pointer goes down and up somewhere on the screen. */
function clickAt(x: number, y: number, target: HTMLElement = dialog(), down = { x, y }): void {
  vi.spyOn(dialog(), "getBoundingClientRect").mockReturnValue(new DOMRect(100, 100, 400, 400));
  react(() => {
    target.dispatchEvent(new PointerEvent("pointerdown", { clientX: down.x, clientY: down.y, bubbles: true }));
    target.dispatchEvent(new MouseEvent("click", { clientX: x, clientY: y, bubbles: true }));
  });
}
/** The pointer sends a click with a count, the keyboard one without. */
function clickBy(count: number, target: HTMLElement, place: MouseEventInit = {}): void {
  react(() => {
    target.dispatchEvent(new PointerEvent("pointerdown", { ...place, bubbles: true }));
    target.dispatchEvent(new MouseEvent("click", { ...place, detail: count, bubbles: true }));
  });
}

test("no question, no dialog", () => {
  expect(page.all("dialog")).toHaveLength(0);
});

test("a question opens a modal dialog; the first key is the harmless one", async () => {
  const showModal = vi.spyOn(HTMLDialogElement.prototype, "showModal");

  void ask();

  expect(showModal).toHaveBeenCalledTimes(1);
  expect(page.text("h2")).toBe(ASKED.title);
  expect(page.text("p")).toBe(ASKED.text);
  expect(dialog().getAttribute("aria-labelledby")).toBe(page.get("h2").id);
  expect(document.activeElement?.textContent).toBe("Cancel");
  showModal.mockRestore();
});

test("the text can follow what happens while the question is open; the dialog stays the same", () => {
  const text = signal("That risks $5.00 more.");
  void ask({ text });
  const before = dialog();

  react(() => (text.value = "That risks $10.00 more."));

  expect(page.text("p")).toBe("That risks $10.00 more.");
  expect(dialog()).toBe(before);
  expect(document.activeElement?.textContent).toBe("Cancel");
});

test("yes and no", async () => {
  const first = ask();
  press("Move the stop");
  expect(await first).toBe(true);
  expect(page.all("dialog")).toHaveLength(0);

  const second = ask();
  press("Cancel");
  expect(await second).toBe(false);
  expect(page.all("dialog")).toHaveLength(0);
});

test("Escape and the back gesture mean no: the browser closes the dialog", async () => {
  const answer = ask();

  react(() => dialog().close());

  expect(await answer).toBe(false);
  expect(question.value).toBeNull();
});

test("a click beside the dialog means no, one on its edge or its text means nothing", async () => {
  const answer = ask();
  clickAt(110, 110);
  clickAt(20, 20, page.get("p"));
  expect(question.value).not.toBeNull();

  clickAt(20, 300);

  expect(await answer).toBe(false);
});

test("a pointer that slides out of the dialog before it is let go is no answer", () => {
  void ask();

  clickAt(20, 300, dialog(), { x: 300, y: 300 });

  expect(question.value).not.toBeNull();
});

test("a dangerous question needs the key to be held", async () => {
  const answer = ask({ yes: "Hold to use the real account", isHeld: true });
  press("Hold to use the real account");
  expect(question.value).not.toBeNull();

  react(() => void page.get(".hold-key").dispatchEvent(new PointerEvent("pointerdown", { bubbles: true })));
  react(() => void vi.advanceTimersByTime(1000));

  expect(await answer).toBe(true);
});

test("a new question starts from the beginning, also when the key of the old one was being held", async () => {
  const first = ask({ yes: "Hold", isHeld: true });
  react(() => void page.get(".hold-key").dispatchEvent(new PointerEvent("pointerdown", { bubbles: true })));
  vi.advanceTimersByTime(500);

  const second = ask({ title: "Another one?", yes: "Hold", isHeld: true });
  expect(await first).toBe(false);
  react(() => void vi.advanceTimersByTime(5000));

  expect(page.text("h2")).toBe("Another one?");
  expect(document.activeElement?.textContent).toBe("Cancel");
  expect(question.value).not.toBeNull();
  press("Cancel");
  expect(await second).toBe(false);
});

test("the second click of a double click is no answer to the question that the first one has raised", async () => {
  const answer = ask();
  vi.spyOn(dialog(), "getBoundingClientRect").mockReturnValue(new DOMRect(100, 100, 400, 400));

  clickBy(2, page.get(".danger-key"));
  clickBy(2, page.get(".plain-key"));
  clickBy(2, dialog(), { clientX: 20, clientY: 300 });
  expect(question.value).not.toBeNull();

  vi.advanceTimersByTime(400);
  clickBy(1, page.get(".danger-key"));

  expect(await answer).toBe(true);
});

test("the second click on an answer does not reach what lies below the dialog", () => {
  void ask();

  press("Cancel");

  const cover = document.querySelector<HTMLElement>(".cover");
  expect(["left", "top", "width", "height"].map((side) => cover?.style.getPropertyValue(`--${side}`))).toEqual([
    "0px",
    "0px",
    `${window.innerWidth}px`,
    `${window.innerHeight}px`,
  ]);
  vi.advanceTimersByTime(400);
  expect(document.querySelector(".cover")).toBeNull();
});
