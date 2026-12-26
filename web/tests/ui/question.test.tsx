// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { askTrader, question } from "../../src/state.ts";
import { QuestionDialog } from "../../src/ui/question.tsx";
import { react, show, type Shown } from "./render.ts";

const ASKED = { title: "Move the stop further away?", text: "That risks $5.00 more.", yes: "Move the stop", isHeld: false };
let page: Shown;

beforeEach(() => {
  question.value = null;
  page = show(<QuestionDialog />);
});

afterEach(() => {
  page.remove();
  vi.useRealTimers();
});

function ask(change: Partial<typeof ASKED> = {}): Promise<boolean> {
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
  vi.useFakeTimers();
  const answer = ask({ yes: "Hold to use the real account", isHeld: true });
  press("Hold to use the real account");
  expect(question.value).not.toBeNull();

  react(() => void page.get(".hold-key").dispatchEvent(new PointerEvent("pointerdown", { bubbles: true })));
  react(() => void vi.advanceTimersByTime(1000));

  expect(await answer).toBe(true);
});

test("a new question starts from the beginning, also when the key of the old one was being held", async () => {
  vi.useFakeTimers();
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
