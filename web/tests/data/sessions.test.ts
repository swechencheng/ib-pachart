import { expect, test } from "vitest";
import { barNumber, SessionIndex } from "../../src/data/sessions.ts";
import { DAY, HOUR, OPEN, session } from "./build.ts";

const index = new SessionIndex([session("2027-01-05", OPEN), session("2027-01-06", OPEN + DAY)]);

test("a moment belongs to the session that is open, the break to none", () => {
  expect(index.at(OPEN - 1)).toBeNull();
  expect(index.at(OPEN)?.date).toBe("2027-01-05");
  expect(index.at(OPEN + 23 * HOUR - 1)?.date).toBe("2027-01-05");
  expect(index.at(OPEN + 23 * HOUR)).toBeNull();
  expect(index.at(OPEN + DAY)?.date).toBe("2027-01-06");
});

test("the next session is the first one that opens later", () => {
  expect(index.after(OPEN - 1)?.date).toBe("2027-01-05");
  expect(index.after(OPEN + 23 * HOUR)?.date).toBe("2027-01-06");
  expect(index.after(OPEN + DAY)).toBeNull();
});

test("bars are counted from the open of the regular hours", () => {
  const today = index.at(OPEN);
  const regular = OPEN + 15.5 * HOUR;

  expect(barNumber(today, regular - 300)).toBeNull();
  expect(barNumber(today, regular)).toBe(1);
  expect(barNumber(today, regular + 80 * 300)).toBe(81);
  expect(barNumber(today, regular + 81 * 300)).toBeNull();
  expect(barNumber(null, regular)).toBeNull();
});

test("a day without regular hours has no bar numbers", () => {
  const holiday = new SessionIndex([["2027-01-18", OPEN, OPEN + 18 * HOUR, 0, 0]]);

  expect(barNumber(holiday.at(OPEN + 16 * HOUR), OPEN + 16 * HOUR)).toBeNull();
});
