// @vitest-environment happy-dom
import { expect, test } from "vitest";
import type { Hours } from "../../src/data/sessions.ts";
import type { Bar, Session } from "../../src/data/types.ts";
import { createTimeAxis } from "../../src/draw/time_axis.ts";
import { barAt, barsFrom, createFakeChart, SPACING } from "./fake_chart.ts";

const at = (text: string): number => Date.parse(text) / 1000;

/** Friday and Monday in winter, with a weekend between them. */
const FRIDAY: Session = {
  date: "2027-01-08",
  open: at("2027-01-07T23:00Z"),
  close: at("2027-01-08T22:00Z"),
  rthOpen: at("2027-01-08T14:30Z"),
  rthClose: at("2027-01-08T21:15Z"),
};
const MONDAY: Session = {
  date: "2027-01-11",
  open: at("2027-01-10T23:00Z"),
  close: at("2027-01-11T22:00Z"),
  rthOpen: at("2027-01-11T14:30Z"),
  rthClose: at("2027-01-11T21:15Z"),
};
const SESSIONS = [FRIDAY, MONDAY];

const axisOf = (bars: readonly Bar[], onChart = bars.length, hours: Hours = "all") => {
  const chart = createFakeChart([], SESSIONS);
  chart.setBars(bars, onChart);
  return { chart, axis: createTimeAxis(chart, () => hours) };
};
const xOfBar = (chart: ReturnType<typeof createFakeChart>, index: number): number | null =>
  chart.chart.timeScale().logicalToCoordinate(index as never);

test("a bar of the chart has the place the chart gives it", () => {
  const { chart, axis } = axisOf(barsFrom(FRIDAY.open, 50));

  expect(axis.xOf(FRIDAY.open + 300 * 20)).toBe(xOfBar(chart, 20));
  expect(axis.indexOf(FRIDAY.open + 300 * 20)).toBe(20);
});

test("the chart may hold only the newest bars", () => {
  const { chart, axis } = axisOf(barsFrom(FRIDAY.open, 50), 10);

  expect(axis.xOf(FRIDAY.open + 300 * 49)).toBe(xOfBar(chart, 9));
  expect(axis.xOf(FRIDAY.open + 300 * 20)).toBe(xOfBar(chart, -20));
});

test("a bar that is not on the chart yet does not move the others", () => {
  const { chart, axis } = axisOf(barsFrom(FRIDAY.open, 50));
  const before = axis.xOf(FRIDAY.open + 300 * 20);
  const chartLags = createFakeChart(barsFrom(FRIDAY.open, 50), SESSIONS);
  const lagging = createTimeAxis(
    { ...chartLags, bars: { bars: [...barsFrom(FRIDAY.open, 50), barAt(FRIDAY.open + 300 * 50)], subscribe: () => () => {} } },
    () => "all",
  );

  expect(lagging.xOf(FRIDAY.open + 300 * 20)).toBe(before);
  expect(lagging.xOf(FRIDAY.open + 300 * 50)).toBe(xOfBar(chart, 50));
});

test("the first bar after a weekend stands right behind the last one before it", () => {
  const { axis } = axisOf(barsFrom(FRIDAY.close - 3000, 10));
  const lastOfFriday = axis.xOf(FRIDAY.close - 300) ?? 0;

  expect(axis.xOf(MONDAY.open)).toBe(lastOfFriday + SPACING);
  expect(axis.xOf(MONDAY.open + 600)).toBe(lastOfFriday + 3 * SPACING);
});

test("a place in the future is the start of a bar that will come, never a time in the break", () => {
  const { axis } = axisOf(barsFrom(FRIDAY.close - 3000, 10));
  const lastOfFriday = axis.xOf(FRIDAY.close - 300) ?? 0;

  expect(axis.timeAt(lastOfFriday + SPACING)).toBe(MONDAY.open);
  expect(axis.timeAt(lastOfFriday + 5 * SPACING + 3)).toBe(MONDAY.open + 4 * 300);
  expect(axis.timeAt(lastOfFriday + 4)).toBe(FRIDAY.close - 300);
});

test("times before the first bar are counted by the calendar", () => {
  const { axis } = axisOf(barsFrom(MONDAY.open, 20));

  expect(axis.indexOf(FRIDAY.close - 300)).toBe(-1);
  expect(axis.indexOf(FRIDAY.close - 3000)).toBe(-10);
  expect(axis.timeOf(-10)).toBe(FRIDAY.close - 3000);
});

test("a hidden bar takes the place of the nearest shown one", () => {
  const regular = [...barsFrom(FRIDAY.rthOpen, 81), ...barsFrom(MONDAY.rthOpen, 5)];
  const { axis } = axisOf(regular, regular.length, "regular");

  expect(axis.indexOf(FRIDAY.rthClose + 3600)).toBe(80);
  expect(axis.indexOf(MONDAY.rthOpen - 3600)).toBe(81);
  expect(axis.indexOf(FRIDAY.open)).toBe(0);
});

test("regular hours go on with regular hours", () => {
  const { axis } = axisOf(barsFrom(FRIDAY.rthOpen, 81), 81, "regular");
  const last = axis.xOf(FRIDAY.rthClose - 300) ?? 0;

  expect(axis.timeAt(last + SPACING)).toBe(MONDAY.rthOpen);
});

test("a time within a bar belongs to that bar, a time in a gap to the nearest one", () => {
  const { axis } = axisOf([...barsFrom(FRIDAY.open, 3), ...barsFrom(FRIDAY.open + 300 * 9, 3)]);

  expect(axis.indexOf(FRIDAY.open + 299)).toBe(0);
  expect(axis.indexOf(FRIDAY.open + 300 * 4)).toBe(2);
  expect(axis.indexOf(FRIDAY.open + 300 * 8)).toBe(3);
});

test("the nearest bar of a time in the future is the last one", () => {
  const { axis } = axisOf(barsFrom(FRIDAY.open, 5));

  expect(axis.barNear(MONDAY.open)?.time).toBe(FRIDAY.open + 4 * 300);
  expect(axis.barNear(FRIDAY.open + 300)?.time).toBe(FRIDAY.open + 300);
  expect(axis.barNear(FRIDAY.open - 9000)?.time).toBe(FRIDAY.open);
});

test("without bars nothing has a place", () => {
  const { axis } = axisOf([]);

  expect(axis.indexOf(FRIDAY.open)).toBeNull();
  expect(axis.timeOf(3)).toBeNull();
  expect(axis.xOf(FRIDAY.open)).toBeNull();
  expect(axis.timeAt(100)).toBeNull();
  expect(axis.barNear(FRIDAY.open)).toBeNull();
});

test("other hours and new sessions count from the next question on", () => {
  let hours: Hours = "all";
  const chart = createFakeChart(barsFrom(FRIDAY.rthClose - 3000, 10), [FRIDAY]);
  const axis = createTimeAxis(chart, () => hours);
  const nextBar = (): number | null => axis.timeOf(10);

  expect(nextBar()).toBe(FRIDAY.rthClose);
  hours = "regular";
  chart.setSessions(SESSIONS);
  expect(nextBar()).toBe(MONDAY.rthOpen);
});
