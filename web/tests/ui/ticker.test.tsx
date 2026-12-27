// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test } from "vitest";
import { live } from "../../src/data/live.ts";
import { SessionIndex } from "../../src/data/sessions.ts";
import { hours } from "../../src/settings.ts";
import { lastPrice, market } from "../../src/state.ts";
import { Ticker } from "../../src/ui/ticker.tsx";
import { bar, closes, DAY, HOUR, OPEN, session } from "../data/build.ts";
import { openPage } from "../fake_page.ts";
import { react, show, type Shown } from "./render.ts";

const TODAY = OPEN + DAY;
let page: Shown;

/** Yesterday closed at 27,600; at the end of its regular hours the price was 27,500. */
beforeEach(() => {
  openPage();
  live.sessions.value = new SessionIndex([session("2027-01-05", OPEN), session("2027-01-06", TODAY)]);
  const yesterday = [...closes(OPEN + 22 * HOUR, [27_500, 27_500]), ...closes(OPEN + 23 * HOUR - 600, [27_550, 27_600])];
  live.store.reset([...yesterday, bar(TODAY, 27_610, 27_650, 27_605, 27_640)], false);
  lastPrice.value = 27_640;
  page = show(<Ticker />);
});

afterEach(() => {
  hours.value = "all";
  page.remove();
});

test("the last price and how far it is from yesterday's close", () => {
  expect(page.text(".ticker-price")).toBe("6910.00");
  expect(page.text(".ticker-change")).toBe("+10.00");
  expect(page.get(".ticker-change").classList).toContain("gain");
});

test("the hours on the chart do not change it, and it is not called like the close that they show", () => {
  react(() => (hours.value = "regular"));

  expect(page.text(".ticker-change")).toBe("+10.00");
  expect(live.levels.value.find(({ name }) => name === "yesterdayClose")?.price).toBe(27_500);
  expect(page.get(".ticker-change").title).toBe("Since the last trade before today's session");
});

test("a tick changes two texts and builds nothing new", () => {
  const nodes = page.all("span");

  react(() => {
    live.store.put([bar(TODAY, 27_610, 27_650, 27_590, 27_590)]);
    lastPrice.value = 27_590;
  });

  expect(page.text(".ticker-price")).toBe("6897.50");
  expect(page.text(".ticker-change")).toBe("−2.50");
  expect(page.get(".ticker-change").classList).toContain("loss");
  expect(page.all("span")).toEqual(nodes);
});

test("neither up nor down", () => {
  react(() => (lastPrice.value = 27_600));

  expect(page.text(".ticker-change")).toBe("0.00");
  expect(page.get(".ticker-change").className).toBe("ticker-change");
});

test("a new day compares with the close of the day before", () => {
  react(() => {
    live.sessions.value = new SessionIndex([
      session("2027-01-06", TODAY),
      session("2027-01-07", TODAY + DAY),
    ]);
    live.store.put([bar(TODAY + DAY, 27_640, 27_644, 27_640, 27_644)]);
    lastPrice.value = 27_644;
  });

  expect(page.text(".ticker-change")).toBe("+1.00");
});

test("without a day before there is a price and nothing to compare it with", () => {
  react(() => live.store.reset([bar(TODAY, 27_610, 27_650, 27_605, 27_640)], false));

  expect(page.text(".ticker-price")).toBe("6910.00");
  expect(page.text(".ticker-change")).toBe("");
});

test("no price yet", () => {
  react(() => {
    market.value = null;
    lastPrice.value = null;
  });

  expect(page.root.textContent).toBe("");
});
