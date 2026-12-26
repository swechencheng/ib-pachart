import { signal } from "@preact/signals";
import { expect, test } from "vitest";
import { createEdit, type Edit, type EditOptions } from "../../src/panel/edit.ts";

interface Desk {
  readonly edit: Edit;
  readonly value: { value: number | null };
  /** Everything that was applied, in order. */
  readonly applied: number[];
}

/** Whole numbers from 1 to 50. */
function open(counts: EditOptions["counts"], start: number | null = 20): Desk {
  const value = signal<number | null>(start);
  const applied: number[] = [];
  const edit = createEdit({
    value,
    counts,
    write: (number) => `${number}.0`,
    read(text) {
      const number = Number(text);
      return /^\d+(\.0)?$/.test(text) && number >= 1 && number <= 50 ? number : null;
    },
    step: (from, by) => (from + by > 50 || from + by < 1 ? null : from + by),
    apply(number) {
      applied.push(number);
      if (counts === "at once") value.value = number;
    },
  });
  return { edit, value, applied };
}

test("a field that nobody touches shows its value, whatever that becomes", () => {
  const { edit, value } = open("at once");
  expect(edit.text.value).toBe("20.0");

  value.value = 21;
  expect(edit.text.value).toBe("21.0");

  value.value = null;
  expect(edit.text.value).toBe("");
  expect(edit.isWrong.value).toBe(false);
});

// --- numbers that count while they are typed: contracts, distances, prices of an order to come ---

test("each valid text counts at once and stays as it was typed until the field is left", () => {
  const { edit, applied } = open("at once");
  edit.begin();

  edit.type("3");
  edit.type("35");
  expect(edit.text.value).toBe("35");
  expect(applied).toEqual([3, 35]);

  edit.finish();
  expect(edit.text.value).toBe("35.0");
});

test("nonsense is marked, does not count, and turns back to what was there before", () => {
  const { edit, value } = open("at once");
  edit.begin();
  edit.type("5");

  edit.type("51");
  expect(edit.isWrong.value).toBe(true);
  expect(value.value).toBe(5);

  edit.finish();
  expect(edit.text.value).toBe("20.0");
  expect(value.value).toBe(20);
  expect(edit.isWrong.value).toBe(false);
});

test("an emptied field is wrong too", () => {
  const { edit } = open("at once");
  edit.begin();

  edit.type("");

  expect(edit.isWrong.value).toBe(true);
});

test("Escape takes back what was typed, Enter makes it the new beginning", () => {
  const { edit, value } = open("at once");
  edit.begin();
  edit.type("30");
  edit.giveUp();
  expect(value.value).toBe(20);
  expect(edit.text.value).toBe("20.0");

  edit.type("30");
  edit.finish();
  edit.type("40");
  edit.giveUp();
  expect(value.value).toBe(30);
});

test("the arrows go on from what is typed, and stop at the end of what is allowed", () => {
  const { edit, value } = open("at once");
  edit.begin();
  edit.type("48");

  edit.step(1);
  expect(edit.text.value).toBe("49.0");
  edit.step(4);
  edit.step(1);
  edit.step(1);

  expect(value.value).toBe(50);
});

test("the arrows make sense of nonsense by going on from the last value", () => {
  const { edit, value } = open("at once");
  edit.begin();
  edit.type("abc");

  edit.step(1);

  expect(value.value).toBe(21);
  expect(edit.isWrong.value).toBe(false);
});

test("a line that is dragged on the chart, or a key beside the field, wins over old typing", () => {
  const { edit, value } = open("at once");
  edit.begin();
  edit.type("99");

  value.value = 33;

  expect(edit.text.value).toBe("33.0");
  expect(edit.isWrong.value).toBe(false);
});

test("an empty field has nothing the arrows could start from", () => {
  const { edit, applied } = open("at once", null);
  edit.begin();

  edit.step(1);
  edit.type("zz");
  edit.finish();
  edit.giveUp();

  expect(applied).toEqual([]);
  expect(edit.text.value).toBe("");
});

// --- the price of a living order: nothing is sent before Enter ---

test("typing sends nothing; Enter or leaving the field does, once", () => {
  const { edit, applied } = open("at the end");
  edit.begin();
  edit.type("3");
  edit.type("30");
  expect(applied).toEqual([]);

  edit.finish();
  edit.finish();

  expect(applied).toEqual([30]);
});

test("the server never overwrites what is being typed", () => {
  const { edit, value } = open("at the end");
  edit.begin();
  edit.type("30");

  value.value = 22;
  expect(edit.text.value).toBe("30");

  edit.giveUp();
  expect(edit.text.value).toBe("22.0");
});

test("the arrows change only the text", () => {
  const { edit, applied } = open("at the end");
  edit.begin();

  edit.step(1);
  edit.step(4);
  expect(edit.text.value).toBe("25.0");
  expect(applied).toEqual([]);

  edit.finish();
  expect(applied).toEqual([25]);
});

test("nonsense and the price that is there already send nothing", () => {
  const { edit, applied } = open("at the end");
  edit.begin();

  edit.type("99");
  edit.finish();
  expect(edit.text.value).toBe("20.0");
  edit.type("20");
  edit.finish();

  expect(applied).toEqual([]);
});

test("a field that is taken away while somebody types sends nothing any more", () => {
  const { edit, applied, value } = open("at the end");
  edit.begin();
  edit.type("30");

  edit.stop();
  edit.finish();

  expect(applied).toEqual([]);
  value.value = 10;
});
