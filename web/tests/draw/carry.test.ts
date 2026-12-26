// @vitest-environment happy-dom
import { beforeEach, expect, test } from "vitest";
import { createBook, type Steps } from "../../src/draw/book.ts";
import { carrySteps, takeSteps } from "../../src/draw/carry.ts";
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

beforeEach(() => sessionStorage.clear());

test("the steps go on after a refresh when the server has what the page had", () => {
  carrySteps("ES", "202703", steps(), TICK);

  expect(takeSteps("ES", "202703", NOW, TICK)).toEqual(steps());
});

test("they are good for one time only", () => {
  carrySteps("ES", "202703", steps(), TICK);
  takeSteps("ES", "202703", NOW, TICK);

  expect(takeSteps("ES", "202703", NOW, TICK)).toBeNull();
});

test.each([
  ["another family", "NQ", "202703", NOW],
  ["another contract", "ES", "202706", NOW],
  ["other drawings, made on another page", "ES", "202703", [line("one")]],
])("steps for %s are not used", (_why, family, month, present) => {
  carrySteps("ES", "202703", steps(), TICK);

  expect(takeSteps(family, month, present, TICK)).toBeNull();
});

test.each(["{", "[]", '{"month":"202703"}', '{"month":"202703","past":[7],"present":[],"future":[]}'])(
  "damaged steps %s are no steps",
  (text) => {
    sessionStorage.setItem("pachart.drawing-steps.ES", text);

    expect(takeSteps("ES", "202703", [], TICK)).toBeNull();
  },
);

test("without a single step there is nothing to carry", () => {
  carrySteps("ES", "202703", { past: [], present: NOW, future: [] }, TICK);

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
  } as unknown as Storage;

  expect(() => carrySteps("ES", "202703", steps(), TICK, blocked)).not.toThrow();
  expect(takeSteps("ES", "202703", NOW, TICK, blocked)).toBeNull();
});
