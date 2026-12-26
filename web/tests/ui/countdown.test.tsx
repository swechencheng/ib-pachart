// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { live } from "../../src/data/live.ts";
import { SessionIndex } from "../../src/data/sessions.ts";
import { timeText } from "../../src/format.ts";
import { connectServer, server } from "../../src/net/api.ts";
import { market, status } from "../../src/state.ts";
import { Countdown, PhoneClock } from "../../src/ui/countdown.tsx";
import { DAY, HOUR, OPEN, session } from "../data/build.ts";
import { openPage } from "../fake_page.ts";
import { react, show, type Shown } from "./render.ts";

const REGULAR = OPEN + 15.5 * HOUR;
let page: Shown | undefined;

beforeEach(() => {
  vi.useFakeTimers();
  openPage();
  live.sessions.value = new SessionIndex([session("2027-01-05", OPEN), session("2027-01-06", OPEN + DAY)]);
});

afterEach(() => {
  page?.remove();
  page = undefined;
  vi.useRealTimers();
});

/** It is this second on the server; the market is open until the end of the session, or closed. */
function at(second: number, isOpen = true): void {
  vi.setSystemTime(second * 1000);
  connectServer({ ...server(), nowMs: () => Date.now() });
  const until = isOpen ? OPEN + 23 * HOUR : OPEN + DAY;
  status.value = { t: "status", feed: "ready", reason: "", markets: { MES: { isOpen, until, isStale: false } } };
}
const pass = (seconds: number): void => react(() => void vi.advanceTimersByTime(seconds * 1000));
const blocks = (shown: Shown): readonly string[] =>
  shown.all(".clock-minutes > i").map((block) => block.style.getPropertyValue("--left"));

test("in regular hours: the time left, the number of the bar and when it closes", () => {
  at(REGULAR + 37 * 300 + 78);

  page = show(<Countdown />);

  expect(page.text(".clock-digits")).toBe("3:42");
  expect(page.text(".clock-words > b")).toBe("Bar 38");
  expect(page.text(".clock-words")).toContain(`closes ${timeText(REGULAR + 38 * 300)}`);
  expect(page.get(".clock").dataset["phase"]).toBe("calm");
});

test("outside of regular hours bars have no number", () => {
  at(OPEN + 78);

  page = show(<Countdown />);

  expect(page.text(".clock-words")).toBe(`closes ${timeText(OPEN + 300)}`);
});

test("second by second to the close, and then the next bar", () => {
  at(OPEN + 269);
  page = show(<Countdown />);
  const seen = [page.text(".clock-digits")];

  for (const seconds of [1, 20, 9, 1]) {
    pass(seconds);
    seen.push(`${page.text(".clock-digits")} ${page.get(".clock").dataset["phase"]}`);
  }

  expect(seen).toEqual(["0:31", "0:30 soon", "0:10 last", "0:01 last", "5:00 calm"]);
});

test("the running block moves for a second at a time, the others stand still", () => {
  at(OPEN + 70);

  page = show(<Countdown />);

  expect(blocks(page).map(Number)).toEqual([1, 1, 1, expect.closeTo(49 / 60), 0]);
  expect(page.all(".clock-minutes > i").map((block) => block.dataset["moving"])).toEqual([
    "false",
    "false",
    "false",
    "true",
    "false",
  ]);
});

test("a closed market: how long, and when it opens in the time of the trader", () => {
  at(OPEN + 23 * HOUR + 60, false);

  page = show(<Countdown />);

  expect(page.text(".clock-digits")).toBe("59:00");
  expect(page.text(".clock-words > b")).toBe("Market closed");
  const weekday = new Date((OPEN + DAY) * 1000).toLocaleDateString("en", { weekday: "short" });
  expect(page.text(".clock-words")).toContain(`opens ${weekday} ${timeText(OPEN + DAY)}`);
  expect(page.get(".clock").dataset["phase"]).toBe("closed");
  expect(blocks(page).map(Number)).toEqual([0, 0, 0, 0, 0]);
});

test("nobody has said yet when the market is open", () => {
  at(OPEN + 5);
  status.value = null;
  live.sessions.value = SessionIndex.empty;

  page = show(<Countdown />);

  expect(page.text(".clock-digits")).toBe("–:––");
  expect(page.text(".clock-words")).toBe("");
});

test("without a symbol the calendar is enough", () => {
  at(OPEN + 5);
  market.value = null;

  page = show(<Countdown />);

  expect(page.text(".clock-digits")).toBe("4:55");
});

test("a screen reader hears what is counted, and only when it asks", () => {
  at(OPEN + 5);
  page = show(<Countdown />);

  expect(page.get(".clock-digits").getAttribute("role")).toBe("timer");
  expect(page.get(".clock-digits").getAttribute("aria-label")).toBe("Time until the bar closes");

  react(() => at(OPEN + 23 * HOUR + 60, false));

  expect(page.get(".clock-digits").getAttribute("aria-label")).toBe("Time until the market opens");
});

test("the phone shows the digits alone", () => {
  at(OPEN + 285);
  page = show(<PhoneClock />);
  expect(page.root.textContent).toBe("0:15");
  expect(page.get(".phone-clock").dataset["phase"]).toBe("soon");

  pass(15);

  expect(page.root.textContent).toBe("5:00");
});

test("no timer is left when the clock is gone", () => {
  at(OPEN + 5);
  const shown = show(<Countdown />);

  shown.remove();
  vi.advanceTimersByTime(0);

  expect(vi.getTimerCount()).toBe(0);
});
