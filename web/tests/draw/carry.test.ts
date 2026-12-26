// @vitest-environment happy-dom
import { beforeEach, expect, test } from "vitest";
import { createBook, type Steps } from "../../src/draw/book.ts";
import { carrySteps, dropSteps, takeSteps } from "../../src/draw/carry.ts";
import type { Drawing } from "../../src/draw/drawing.ts";
import { line } from "./samples.ts";

const TICK = 0.25;
const NOW = [line("one"), line("two")];

function steps(): Steps {
  const book = createBook();
  book.record([line("one")]);
  book.record(NOW);
  book.record([line("two")]);
  book.undo();
  return book.steps(20);
}

const carry = (saved: readonly Drawing[] | null = NOW): void =>
  carrySteps("ES", { month: "202703", steps: steps(), saved }, TICK);

beforeEach(() => sessionStorage.clear());

test("the steps go on after a refresh when the server has what the page had", () => {
  carry();

  expect(takeSteps("ES", "202703", NOW, TICK)).toEqual(steps());
});

test("also when the last change of the page has not reached the server", () => {
  carry([line("one")]);

  expect(takeSteps("ES", "202703", [line("one")], TICK)).toEqual(steps());
});

test("they are good for one time only", () => {
  carry();
  takeSteps("ES", "202703", NOW, TICK);

  expect(takeSteps("ES", "202703", NOW, TICK)).toBeNull();
});

test.each([
  ["another family", "NQ", "202703", NOW],
  ["another contract", "ES", "202706", NOW],
  ["other drawings, made on another page", "ES", "202703", [line("other")]],
])("steps for %s are not used", (_why, family, month, present) => {
  carry();

  expect(takeSteps(family, month, present, TICK)).toBeNull();
});

test("a page that does not know what the server has goes by its own drawings only", () => {
  carry(null);
  expect(takeSteps("ES", "202703", [], TICK)).toBeNull();

  carry(null);
  expect(takeSteps("ES", "202703", NOW, TICK)).toEqual(steps());
});

test("a page that stays needs them no more", () => {
  carry();
  dropSteps("ES");

  expect(sessionStorage.length).toBe(0);
});

test.each(["{", "[]", '{"month":"202703"}', '{"month":"202703","past":[7],"present":[],"future":[]}'])(
  "damaged steps %s are no steps",
  (text) => {
    sessionStorage.setItem("pachart.drawing-steps.ES", text);

    expect(takeSteps("ES", "202703", [], TICK)).toBeNull();
  },
);

test("without a single step there is nothing to carry", () => {
  carrySteps("ES", { month: "202703", steps: { past: [], present: NOW, future: [] }, saved: NOW }, TICK);

  expect(sessionStorage.length).toBe(0);
});

test("a storage that is full or blocked does not stop the page", () => {
  const blocked = {
    getItem: () => {
      throw new DOMException("blocked");
    },
    setItem: () => {
      throw new DOMException("full");
    },
    removeItem: () => {
      throw new DOMException("blocked");
    },
  } as unknown as Storage;

  expect(() => carrySteps("ES", { month: "202703", steps: steps(), saved: NOW }, TICK, blocked)).not.toThrow();
  expect(() => dropSteps("ES", blocked)).not.toThrow();
  expect(takeSteps("ES", "202703", NOW, TICK, blocked)).toBeNull();
});
