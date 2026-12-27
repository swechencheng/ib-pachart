import { effect } from "@preact/signals";
import { expect, test, vi } from "vitest";
import { createBook } from "../../src/draw/book.ts";
import { shifted } from "../../src/draw/drawing.ts";
import { line } from "./samples.ts";

const [one, two, three] = [line("one"), line("two"), line("three")];

test("steps can be taken back and done again", () => {
  const book = createBook();
  book.record([one]);
  book.record([one, two]);

  expect(book.undo()).toBe(true);
  expect(book.drawings.value).toEqual([one]);
  expect(book.undo()).toBe(true);
  expect(book.drawings.value).toEqual([]);
  expect(book.redo()).toBe(true);
  expect(book.redo()).toBe(true);
  expect(book.drawings.value).toEqual([one, two]);
});

test("at the ends there is nothing to take back and nothing to do again", () => {
  const book = createBook();

  expect(book.undo()).toBe(false);
  expect(book.redo()).toBe(false);
  expect(book.drawings.value).toEqual([]);
});

test("a new step ends what could be done again", () => {
  const book = createBook();
  book.record([one]);
  book.undo();
  book.record([two]);

  expect(book.redo()).toBe(false);
  expect(book.drawings.value).toEqual([two]);
});

test("a step that changes nothing is no step", () => {
  const book = createBook();
  book.record([one]);
  const heard = vi.fn();
  effect(() => void heard(book.drawings.value));
  book.record([{ ...one }]);

  expect(heard).toHaveBeenCalledTimes(1);
  book.undo();
  expect(book.drawings.value).toEqual([]);
});

test("a hundred steps are kept", () => {
  const book = createBook();
  for (let ticks = 0; ticks < 130; ticks += 1) book.record([line("one", ticks)]);

  let steps = 0;
  while (book.undo()) steps += 1;

  expect(steps).toBe(100);
  expect(book.drawings.value).toEqual([line("one", 29)]);
});

test("other drawings from the server cannot be taken back", () => {
  const book = createBook();
  book.record([one]);
  book.open([two, three]);

  expect(book.undo()).toBe(false);
  expect(book.drawings.value).toEqual([two, three]);
});

test("the same drawings from the server leave everything as it is", () => {
  const book = createBook();
  book.record([one]);
  book.record([one, two]);
  const before = book.drawings.value;
  book.open([{ ...one }, { ...two }]);

  expect(book.drawings.value).toBe(before);
  expect(book.undo()).toBe(true);
});

test("a shift for another contract goes through all steps", () => {
  const book = createBook();
  book.record([one]);
  book.record([one, two]);
  book.undo();
  book.shift(50);
  book.shift(-10);

  expect(book.shiftedBy.value).toBe(40);
  expect(book.drawings.value).toEqual(shifted([one], 40));
  book.redo();
  expect(book.drawings.value).toEqual(shifted([one, two], 40));
});

test("the steps can be carried over to the next page", () => {
  const book = createBook();
  book.record([one]);
  book.record([one, two]);
  book.record([two]);
  book.undo();

  const next = createBook();
  next.restore(JSON.parse(JSON.stringify(book.steps(1))) as ReturnType<typeof book.steps>);

  expect(next.drawings.value).toEqual([one, two]);
  expect(next.undo()).toBe(true);
  expect(next.drawings.value).toEqual([one]);
  expect(next.undo()).toBe(false);
  next.redo();
  next.redo();
  expect(next.drawings.value).toEqual([two]);
});
