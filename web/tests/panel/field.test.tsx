// @vitest-environment happy-dom
import { signal } from "@preact/signals";
import type { JSX } from "preact";
import { expect, test, vi } from "vitest";
import { Field } from "../../src/panel/field.tsx";
import { openStage, type Stage, strike, typeInto } from "./stage.ts";

const price = signal<number | null>(100);
const isThere = signal(true);
const isOff = signal(false);
let applied: number[] = [];
let done: string[] = [];

function Page(): JSX.Element {
  return (
    <>
      {isThere.value && (
        <Field
          label="Price"
          counts="at the end"
          value={price}
          isOff={isOff.value}
          write={(value) => value.toFixed(1)}
          read={(text) => (/^\d+(\.0)?$/.test(text) ? Number(text) : null)}
          step={(from, by) => from + by}
          apply={(value) => void applied.push(value)}
          start={() => 77}
          onDone={(by) => void done.push(by)}
        />
      )}
    </>
  );
}

function open(): { stage: Stage; field: HTMLInputElement } {
  [price.value, isThere.value, isOff.value, applied, done] = [100, true, false, [], []];
  const stage = openStage(<Page />);
  return { stage, field: stage.get<HTMLInputElement>("input") };
}

test("a field has a name and shows its value", () => {
  const { stage, field } = open();
  expect(field.getAttribute("aria-label")).toBe("Price");
  expect(field.value).toBe("100.0");

  stage.frame(() => (price.value = 101));

  expect(field.value).toBe("101.0");
});

test("clicking into it selects everything, so that typing replaces it", () => {
  const { field } = open();

  field.focus();

  expect([field.selectionStart, field.selectionEnd]).toEqual([0, 5]);
});

test("fast typing is not selected after all: the next figure would replace it", async () => {
  const { stage, field } = open();

  field.focus();
  typeInto(field, "10");
  await stage.pass(0);

  expect([field.selectionStart, field.selectionEnd]).toEqual([2, 2]);
});

test("a field that was left at once is not selected later: the next Tab would start from it", async () => {
  const { stage, field } = open();
  const select = vi.spyOn(field, "select");

  field.focus();
  field.blur();
  await stage.pass(100);

  expect(select).toHaveBeenCalledTimes(1);
});

test("Enter applies and selects again", async () => {
  const { stage, field } = open();

  typeInto(field, "105");
  expect(applied).toEqual([]);
  field.setSelectionRange(3, 3);
  strike(field, "Enter");
  await stage.pass(0);

  expect(applied).toEqual([105]);
  expect([field.selectionStart, field.selectionEnd]).toEqual([0, 5]);
});

test("a click into a field that still has the focus after Enter selects everything too", () => {
  const { field } = open();
  field.focus();
  typeInto(field, "105");
  strike(field, "Enter");

  field.setSelectionRange(3, 3); // where the mouse puts the caret
  field.click();

  expect([field.selectionStart, field.selectionEnd]).toEqual([0, 5]);
});

test("a click leaves alone what is being typed, and a part that the mouse has marked", () => {
  const { field } = open();
  field.focus();
  field.setSelectionRange(4, 5);
  field.click();
  expect([field.selectionStart, field.selectionEnd]).toEqual([4, 5]);

  typeInto(field, "10");
  field.setSelectionRange(1, 1);
  field.click();

  expect([field.selectionStart, field.selectionEnd]).toEqual([1, 1]);
});

test("leaving applies, Escape turns back", () => {
  const { stage, field } = open();
  typeInto(field, "105");
  stage.frame(() => field.blur());
  expect(applied).toEqual([105]);

  typeInto(field, "999");
  strike(field, "Escape");
  stage.frame(() => field.blur());

  expect(applied).toEqual([105]);
  expect(field.value).toBe("100.0");
});

test("nonsense turns back to what was there when the trader came to the field", () => {
  const { stage, field } = open();
  stage.frame(() => (price.value = 120));

  stage.frame(() => field.focus());
  typeInto(field, "abc");
  stage.frame(() => field.blur());

  expect(field.value).toBe("120.0");
});

test("nonsense is marked while it is there", () => {
  const { field } = open();

  typeInto(field, "abc");
  expect(field.getAttribute("aria-invalid")).toBe("true");

  strike(field, "Enter");
  expect(field.getAttribute("aria-invalid")).toBe("false");
  expect(field.value).toBe("100.0");
});

test("the arrows move by one, with shift by four, and leave the cursor and the page alone", () => {
  const { field } = open();
  field.focus();

  expect(strike(field, "ArrowUp")).toBe(false);
  expect(field.value).toBe("101.0");
  strike(field, "ArrowUp", true);
  expect(field.value).toBe("105.0");
  strike(field, "ArrowDown");

  expect(field.value).toBe("104.0");
  expect(strike(field, "ArrowLeft")).toBe(true);
});

test("a field that vanishes while somebody types sends nothing, although the browser tells that it was left", () => {
  const { stage, field } = open();
  typeInto(field, "105");
  const lose = (): void => void field.dispatchEvent(new FocusEvent("blur"));

  stage.frame(() => (isThere.value = false));
  lose();

  expect(applied).toEqual([]);
});

/** Chrome takes the focus away from a field that is off, and tells the field. The test DOM does neither. */
function loseFocusAsInChrome(field: HTMLInputElement): void {
  const other = document.body.appendChild(document.createElement("button"));
  other.focus();
  field.dispatchEvent(new FocusEvent("blur"));
  other.remove();
}

test("a field that goes off under the typing hands applies nothing and shows its value again", () => {
  const { stage, field } = open();
  typeInto(field, "105");

  stage.frame(() => (isOff.value = true));
  stage.frame(() => loseFocusAsInChrome(field));

  expect(field.disabled).toBe(true);
  expect(applied).toEqual([]);
  expect(field.value).toBe("100.0");
});

test("an empty field begins with a proposal", () => {
  const { stage, field } = open();
  stage.frame(() => (price.value = null));

  stage.frame(() => field.focus());

  expect(applied).toEqual([77]);
});

test("it says when the typing is over, and how", () => {
  const { stage, field } = open();

  typeInto(field, "105");
  expect(done).toEqual([]);
  strike(field, "Enter");
  strike(field, "Escape");
  stage.frame(() => field.blur());

  expect(done).toEqual(["key", "key", "leaving"]);
});

test("going to another window and back is no end of the typing", () => {
  const { stage, field } = open();
  typeInto(field, "105");

  // The browser tells the field that it was left, but it is still the active one of its page.
  stage.frame(() => void field.dispatchEvent(new FocusEvent("blur")));
  expect(applied).toEqual([]);
  stage.frame(() => void field.dispatchEvent(new FocusEvent("focus")));
  expect(field.value).toBe("105");

  strike(field, "Enter");
  expect(applied).toEqual([105]);
});
