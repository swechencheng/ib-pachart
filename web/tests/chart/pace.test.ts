// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test } from "vitest";
import { atMostEvery, everyFrame } from "../../src/chart/pace.ts";
import { closeStage, openStage, type Stage } from "./stage.ts";

let stage: Stage;
beforeEach(() => {
  stage = openStage();
});
afterEach(closeStage);

test("many changes between two frames are one call in the next frame", () => {
  const calls: number[] = [];
  const pace = everyFrame((now) => calls.push(now), () => {});

  pace.ask();
  pace.ask();
  expect(calls).toHaveLength(0);
  stage.frame();
  stage.frame();

  expect(calls).toHaveLength(1);
});

test("our call comes before the paint it wakes, in every frame", () => {
  const order: string[] = [];
  let isPlanned = false;
  // Like the library: one paint per frame, planned by whoever changes something first.
  const wake = (): void => {
    if (isPlanned) return;
    isPlanned = true;
    requestAnimationFrame(() => {
      isPlanned = false;
      order.push("paint");
      pace.painted();
    });
  };
  const pace = everyFrame(() => {
    order.push("run");
    if (order.length < 6) pace.ask();
  }, wake);

  pace.ask();
  for (let index = 0; index < 5; index += 1) stage.frame();

  expect(order).toEqual(["run", "paint", "run", "paint", "run", "paint", "run", "paint"]);
});

test("a call that was taken back does not come", () => {
  const calls: number[] = [];
  const pace = everyFrame((now) => calls.push(now), () => {});

  pace.ask();
  pace.cancel();
  stage.frame();
  expect(calls).toHaveLength(0);

  pace.ask();
  stage.frame();
  expect(calls).toHaveLength(1);
});

test("the first call comes at once, the following ones wait for their time and the last one is never lost", () => {
  let calls = 0;
  const pace = atMostEvery(250, () => (calls += 1));

  pace.ask();
  expect(calls).toBe(1);
  pace.ask();
  pace.ask();
  stage.frame(200);
  expect(calls).toBe(1);
  stage.frame(50);
  expect(calls).toBe(2);
  stage.frame(1000);
  expect(calls).toBe(2);
  pace.ask();
  expect(calls).toBe(3);
});

test("a waiting call can be taken back", () => {
  let calls = 0;
  const pace = atMostEvery(250, () => (calls += 1));

  pace.ask();
  pace.ask();
  pace.cancel();
  stage.frame(1000);

  expect(calls).toBe(1);
});
