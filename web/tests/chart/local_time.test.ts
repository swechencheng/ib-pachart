import { afterEach, expect, test, vi } from "vitest";

type LocalTime = typeof import("../../src/chart/local_time.ts");

/** The offsets are remembered, so every zone gets a fresh module. */
async function viewerIn(zone: string): Promise<LocalTime> {
  vi.stubEnv("TZ", zone);
  vi.resetModules();
  return import("../../src/chart/local_time.ts");
}
const utc = (text: string): number => Date.parse(`${text}Z`) / 1000;
const [HOUR, DAY, MONTH, YEAR] = [30, 50, 60, 70];

afterEach(() => vi.unstubAllEnvs());

test.each(["Europe/Stockholm", "America/New_York", "Asia/Kolkata", "Australia/Lord_Howe", "UTC"])(
  "a year of bars has the labels and the days of a clock in %s",
  async (zone) => {
    const { dayText, hourText, monthText, tickWeight, yearText } = await viewerIn(zone);
    const two = (value: number): string => String(value).padStart(2, "0");
    const wrong: string[] = [];

    for (let time = utc("2026-01-01T00:05"); time < utc("2027-01-10T00:00"); time += 300) {
      const [now, before] = [new Date(time * 1000), new Date((time - 300) * 1000)];
      const weekday = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"][now.getDay()];
      const texts = [hourText(time), dayText(time), yearText(time)].join(" ");
      if (texts !== `${two(now.getHours())}:${two(now.getMinutes())} ${weekday} ${now.getDate()} ${now.getFullYear()}`) wrong.push(texts);
      const weight = tickWeight(time, time - 300);
      if (now.getMonth() !== before.getMonth() && weight < MONTH) wrong.push(`month at ${monthText(time)}`);
      if (now.getDate() === before.getDate() && weight >= DAY) wrong.push(`day at ${texts}`);
      if (now.getDate() !== before.getDate() && weight < HOUR) wrong.push(`no day at ${texts}`);
    }

    expect(wrong).toEqual([]);
  },
);

test("in Stockholm a new day starts with the session after the daily break", async () => {
  const { dayText, hourText, tickWeight } = await viewerIn("Europe/Stockholm");
  const [last, first] = [utc("2026-12-21T21:55"), utc("2026-12-21T23:00")];

  expect([hourText(last), hourText(first), dayText(first)]).toEqual(["22:55", "00:00", "Tue 22"]);
  expect(tickWeight(first, last)).toBe(DAY);
});

test("in the week in which only Europe is back on winter time the session opens before midnight", async () => {
  const { hourText, tickWeight } = await viewerIn("Europe/Stockholm");
  const [last, first, midnight] = [utc("2026-10-27T20:55"), utc("2026-10-27T22:00"), utc("2026-10-27T23:00")];

  expect([hourText(last), hourText(first), hourText(midnight)]).toEqual(["21:55", "23:00", "00:00"]);
  expect(tickWeight(first, last)).toBe(HOUR);
  expect(tickWeight(midnight, midnight - 300)).toBe(DAY);
});

test("a session that opens on Sunday evening leaves the room to the label of Monday", async () => {
  const { tickWeight } = await viewerIn("Europe/Stockholm");
  const [friday, sunday, monday] = [utc("2026-10-23T20:55"), utc("2026-10-25T22:00"), utc("2026-10-25T23:00")];

  expect(tickWeight(sunday, friday)).toBeLessThan(DAY);
  expect(tickWeight(monday, monday - 300)).toBe(DAY);
});

test("the hour that comes twice in autumn is labelled twice", async () => {
  const { hourText, tickWeight } = await viewerIn("Europe/Stockholm");
  const [first, second] = [utc("2026-10-25T00:00"), utc("2026-10-25T01:00")];

  expect([hourText(first), hourText(second)]).toEqual(["02:00", "02:00"]);
  expect(tickWeight(second, second - 300)).toBeGreaterThan(0);
});

test("a new month and a new year weigh more than a day", async () => {
  const { monthText, tickWeight, yearText } = await viewerIn("Europe/Stockholm");
  const [march, january] = [utc("2026-02-28T23:00"), utc("2026-12-31T23:00")];

  expect([tickWeight(march, march - 300), monthText(march)]).toEqual([MONTH, "Mar"]);
  expect([tickWeight(january, january - 300), yearText(january)]).toEqual([YEAR, "2027"]);
});

test("finer labels are lighter, and a bar at an odd second has none", async () => {
  const { tickWeight } = await viewerIn("UTC");
  const noon = utc("2026-12-22T12:00");
  const at = (minutes: number): number => tickWeight(noon + minutes * 60, noon + (minutes - 5) * 60);

  expect([at(0), at(360), at(180), at(60), at(30), at(5)]).toEqual([33, 32, 31, 30, 22, 21]);
  expect(tickWeight(noon + 60, noon)).toBe(20);
  expect(tickWeight(noon, noon)).toBe(0);
});

test("the label under the crosshair names the moment completely", async () => {
  const { momentText } = await viewerIn("Europe/Stockholm");

  expect(momentText(utc("2027-01-14T13:35"))).toBe("Thu 14 Jan 14:35");
});
