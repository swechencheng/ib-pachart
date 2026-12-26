import { expect, test } from "vitest";
import type { Session } from "../../src/data/types.ts";
import { createCalendar } from "../../src/draw/calendar.ts";

const at = (text: string): number => Date.parse(text) / 1000;

/** Times in UTC. Regular hours are left out on a holiday. */
const session = (date: string, open: string, close: string, regular?: readonly [string, string]): Session => ({
  date,
  open: at(open),
  close: at(close),
  rthOpen: regular === undefined ? at(open) : at(regular[0]),
  rthClose: regular === undefined ? at(open) : at(regular[1]),
});

const THURSDAY = session("2027-03-11", "2027-03-10T23:00Z", "2027-03-11T22:00Z", ["2027-03-11T14:30Z", "2027-03-11T21:15Z"]);
const FRIDAY = session("2027-03-12", "2027-03-11T23:00Z", "2027-03-12T22:00Z", ["2027-03-12T14:30Z", "2027-03-12T21:15Z"]);
/** New York has changed to summer time on Sunday morning: everything is an hour earlier in UTC. */
const MONDAY = session("2027-03-15", "2027-03-14T22:00Z", "2027-03-15T21:00Z", ["2027-03-15T13:30Z", "2027-03-15T20:15Z"]);
/** A holiday: an early end and no regular hours. */
const HOLIDAY = session("2027-03-16", "2027-03-15T22:00Z", "2027-03-16T17:00Z");
const WEDNESDAY = session("2027-03-17", "2027-03-16T22:00Z", "2027-03-17T21:00Z", ["2027-03-17T13:30Z", "2027-03-17T20:15Z"]);
const TABLE = [THURSDAY, FRIDAY, MONDAY, HOLIDAY, WEDNESDAY];

const allHours = createCalendar(TABLE, "all");
const regularHours = createCalendar(TABLE, "regular");
const barsBetween = (calendar: typeof allHours, from: string, to: string): number =>
  calendar.numberOf(at(to)) - calendar.numberOf(at(from));

test("one bar follows the other within a session", () => {
  expect(barsBetween(allHours, "2027-03-11T15:00Z", "2027-03-11T15:05Z")).toBe(1);
  expect(barsBetween(allHours, "2027-03-11T15:00Z", "2027-03-11T16:00Z")).toBe(12);
});

test("a time within a bar belongs to that bar", () => {
  expect(barsBetween(allHours, "2027-03-11T15:00Z", "2027-03-11T15:04:59Z")).toBe(0);
});

test("the last bar before the daily break and the first one after it are neighbours", () => {
  expect(barsBetween(allHours, "2027-03-11T21:55Z", "2027-03-11T23:00Z")).toBe(1);
});

test("the last bar of Friday and the first one of Sunday evening are neighbours, over the change to summer time", () => {
  expect(barsBetween(allHours, "2027-03-12T21:55Z", "2027-03-14T22:00Z")).toBe(1);
});

test("a day has 276 bars, a day with an early end fewer", () => {
  expect(barsBetween(allHours, "2027-03-11T23:00Z", "2027-03-14T22:00Z")).toBe(276);
  expect(barsBetween(allHours, "2027-03-15T22:00Z", "2027-03-16T22:00Z")).toBe(19 * 12);
});

test("regular hours have 81 bars, and a holiday has none", () => {
  expect(barsBetween(regularHours, "2027-03-11T14:30Z", "2027-03-12T14:30Z")).toBe(81);
  expect(barsBetween(regularHours, "2027-03-15T20:10Z", "2027-03-17T13:30Z")).toBe(1);
});

test.each([
  ["shortly after the end", "2027-03-11T22:10Z", "2027-03-11T21:55Z"],
  ["shortly before the beginning", "2027-03-11T22:50Z", "2027-03-11T23:00Z"],
])("a time in a break %s belongs to the nearest bar", (_where, time, bar) => {
  expect(allHours.numberOf(at(time))).toBe(allHours.numberOf(at(bar)));
});

test("an evening is nearer to the end of the regular hours before it, a morning to the next ones", () => {
  expect(regularHours.numberOf(at("2027-03-12T01:00Z"))).toBe(regularHours.numberOf(at("2027-03-11T21:10Z")));
  expect(regularHours.numberOf(at("2027-03-12T13:00Z"))).toBe(regularHours.numberOf(at("2027-03-12T14:30Z")));
});

test.each([
  ["all hours", allHours],
  ["regular hours", regularHours],
])("counting %s forward and back again gives the same bar", (_hours, calendar) => {
  const first = calendar.numberOf(at("2027-03-01T15:00Z"));

  for (let number = first; number < first + 9000; number += 7) {
    expect(calendar.numberOf(calendar.timeOf(number))).toBe(number);
  }
});

test("before and after the known sessions the weeks repeat, so that weekends stay without bars", () => {
  const weekBack = barsBetween(allHours, "2027-03-03T23:00Z", "2027-03-10T23:00Z");
  const weekAhead = barsBetween(allHours, "2027-03-17T13:30Z", "2027-03-24T13:30Z");

  expect(weekBack).toBeLessThanOrEqual(5 * 276);
  expect(weekBack).toBeGreaterThan(4 * 276);
  expect(weekAhead).toBeLessThanOrEqual(5 * 276);
  expect(weekAhead).toBeGreaterThan(4 * 276);
});

test("a time far beyond everything known still has a bar, later ones a later one", () => {
  const early = allHours.numberOf(at("2020-01-01T00:00Z"));
  const late = allHours.numberOf(at("2031-01-01T00:00Z"));

  expect(early).toBeLessThan(allHours.numberOf(at("2020-01-02T00:00Z")));
  expect(late).toBeGreaterThan(allHours.numberOf(at("2030-12-31T00:00Z")));
  expect(allHours.numberOf(allHours.timeOf(late))).toBe(late);
  expect(allHours.numberOf(allHours.timeOf(early))).toBe(early);
});

test("without any session the clock counts", () => {
  const calendar = createCalendar([], "all");

  expect(barsBetween(calendar, "2027-03-11T15:00Z", "2027-03-12T15:00Z")).toBe(288);
  expect(calendar.timeOf(calendar.numberOf(at("2027-03-11T15:02Z")))).toBe(at("2027-03-11T15:00Z"));
});
