import { expect, test } from "vitest";
import { SessionIndex } from "../../src/data/sessions.ts";
import { clockFace, leftInMinute } from "../../src/ui/bar_clock.ts";
import { DAY, HOUR, OPEN, session } from "../data/build.ts";

const CLOSE = OPEN + 23 * HOUR;
const sessions = new SessionIndex([session("2027-01-05", OPEN), session("2027-01-06", OPEN + DAY)]);
const open = { isOpen: true, until: CLOSE, isStale: false };
const closed = { isOpen: false, until: OPEN + DAY, isStale: false };

test("counts from five minutes down to one second, then the next bar begins", () => {
  const left = [0, 1, 299, 300, 301].map((after) => clockFace(OPEN + after, open, sessions)?.left);

  expect(left).toEqual([300, 299, 1, 300, 299]);
});

test("says when the bar closes, and its number in regular hours", () => {
  expect(clockFace(OPEN + 78, open, sessions)).toEqual({ phase: "calm", left: 222, moment: OPEN + 300, bar: null });

  const inRegularHours = OPEN + 15.5 * HOUR + 37 * 300 + 78;

  expect(clockFace(inRegularHours, open, sessions)).toMatchObject({ left: 222, bar: 38 });
});

test.each([
  [31, "calm"],
  [30, "soon"],
  [11, "soon"],
  [10, "last"],
  [1, "last"],
])("with %i seconds left the bar is %s", (left, phase) => {
  expect(clockFace(OPEN + 300 - left, open, sessions)?.phase).toBe(phase);
});

test("a closed market: the time until it opens", () => {
  expect(clockFace(CLOSE + 600, closed, sessions)).toEqual({ phase: "closed", left: HOUR - 600, moment: OPEN + DAY, bar: null });
});

test("the end of trading ends the bar, also between two marks of five minutes", () => {
  const early = { ...open, until: OPEN + 420 };

  expect(clockFace(OPEN + 310, early, sessions)).toMatchObject({ left: 110, moment: OPEN + 420 });
});

test("the market closes and opens by the clock, whenever the server says so", () => {
  expect(clockFace(CLOSE - 1, open, sessions)).toMatchObject({ phase: "last", left: 1 });
  expect(clockFace(CLOSE, open, sessions)).toMatchObject({ phase: "closed", left: HOUR, moment: OPEN + DAY });

  expect(clockFace(OPEN + DAY - 1, closed, sessions)).toMatchObject({ phase: "closed", left: 1 });
  expect(clockFace(OPEN + DAY, closed, sessions)).toMatchObject({ phase: "calm", left: 300 });
});

test("without a word of the server the known sessions count", () => {
  expect(clockFace(OPEN + 1, undefined, sessions)).toMatchObject({ phase: "calm", left: 299 });
  expect(clockFace(CLOSE + 1, undefined, sessions)).toMatchObject({ phase: "closed", left: HOUR - 1 });
});

test("nothing known, nothing shown", () => {
  expect(clockFace(OPEN, undefined, SessionIndex.empty)).toBeNull();
  expect(clockFace(OPEN + DAY + 23 * HOUR, undefined, sessions)).toBeNull();
  expect(clockFace(CLOSE, open, SessionIndex.empty)).toBeNull();
});

// --- the five blocks ---

test("the blocks empty from the last to the first, each during its minute", () => {
  const at = (left: number): readonly number[] => [0, 1, 2, 3, 4].map((minute) => leftInMinute(left, minute).left);

  expect(at(300)).toEqual([1, 1, 1, 1, 1]);
  expect(at(270)).toEqual([1, 1, 1, 1, 29 / 60]);
  expect(at(240)).toEqual([1, 1, 1, 1, 0]);
  expect(at(61)).toEqual([1, 0, 0, 0, 0]);
  expect(at(1)).toEqual([0, 0, 0, 0, 0]);
  expect(at(0)).toEqual([0, 0, 0, 0, 0]);
});

test("a block moves only within its minute, so that it is full at once when a new bar begins", () => {
  const moving = (left: number): readonly boolean[] => [0, 1, 2, 3, 4].map((minute) => leftInMinute(left, minute).isMoving);

  expect(moving(300)).toEqual([false, false, false, false, false]);
  expect(moving(299)).toEqual([false, false, false, false, true]);
  expect(moving(241)).toEqual([false, false, false, false, true]);
  expect(moving(240)).toEqual([false, false, false, false, false]);
  expect(moving(200)).toEqual([false, false, false, true, false]);
});
