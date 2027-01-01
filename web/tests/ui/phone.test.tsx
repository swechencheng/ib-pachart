// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test } from "vitest";
import { isGreeted, isMisfit } from "../../src/net/line.ts";
import { isBarCountShown, shownLevels, watchedSymbol } from "../../src/settings.ts";
import { hello, market, status } from "../../src/state.ts";
import { PhoneHeader } from "../../src/ui/phone.tsx";
import { type FakeServer, MES, openPage } from "../fake_page.ts";
import { react, show, type Shown } from "./render.ts";

let server: FakeServer;
let page: Shown;

beforeEach(() => {
  server = openPage();
  isGreeted.value = true;
  isMisfit.value = false;
  watchedSymbol.value = null;
  status.value = { t: "status", feed: "ready", reason: "", markets: {} };
  if (hello.value !== null) {
    hello.value = { ...hello.value, instruments: ["MES", "ES", "NQ"].map((symbol) => ({ ...MES, symbol })) };
  }
  page = show(<PhoneHeader />);
});

afterEach(() => page.remove());

function press(name: string): void {
  const found = page.all("button").filter((item) => (item.getAttribute("aria-label") ?? item.textContent) === name).at(-1);
  if (found === undefined) throw new Error(`no key "${name}"`);
  react(() => found.click());
}
const isOpen = (): boolean => page.all("dialog").length === 1;

test("one line: symbol, price, time left, and a dot that a screen reader can say", () => {
  expect(page.all("header button").map((item) => item.textContent)).toEqual(["MES"]);
  expect(page.text(".ticker-price")).toBe("6910.00");
  expect(page.all('header [role="timer"]')).toHaveLength(1);
  expect(page.text("header .link .long")).toBe("Live");
  expect(isOpen()).toBe(false);
});

test("a tap anywhere on the line opens the sheet", () => {
  react(() => page.get(".ticker").click());

  expect(isOpen()).toBe(true);
  expect(page.text("dialog h2")).toBe("Micro E-mini S&P 500, MESH7");
  expect(page.all("dialog .symbols > button").map((item) => item.textContent)).toEqual(["MES", "ES", "NQ"]);
});

test("the sheet opens at its title: a ring around a symbol would look like a choice", () => {
  press("MES");

  expect(page.all("dialog [autofocus]").map((item) => item.tagName)).toEqual(["H2"]);
});

test("another symbol: asked for, and the chart is in sight again", () => {
  press("MES");

  press("NQ");

  expect(server.calls).toEqual(["watch NQ"]);
  expect(isOpen()).toBe(false);
});

test("the switches of the levels leave the sheet open", () => {
  press("MES");

  press("Today's open");

  expect(shownLevels.value.todayOpen).toBe(false);
  expect(isOpen()).toBe(true);
  press("Today's open");
});

test("the bar count has a key for on and one for off, and the sheet stays open", () => {
  press("MES");
  const chosen = (): (string | null)[] => page.all('[aria-label="Bar count"] [aria-pressed="true"]').map((item) => item.textContent);
  expect(chosen()).toEqual(["On"]);

  press("Off");
  expect(isBarCountShown.value).toBe(false);
  expect(chosen()).toEqual(["Off"]);

  press("On");
  expect(isBarCountShown.value).toBe(true);
  expect(isOpen()).toBe(true);
});

test("who wants to see the bar count cannot switch it off by pressing for it", () => {
  press("MES");

  press("On");

  expect(isBarCountShown.value).toBe(true);
});

test("the sheet says in words what the dot means", () => {
  react(() => (status.value = { t: "status", feed: "down", reason: "no gateway on port 4001", markets: {} }));
  press("MES");

  expect(page.text("dialog .link .long")).toBe("Gateway not connected");
  expect(page.text(".sheet-reason")).toBe("No gateway on port 4001.");
});

test("a coming roll is mentioned there", () => {
  react(() => {
    if (market.value === null) return;
    market.value = { ...market.value, roll: { date: "2027-03-15", next: "MESM7", state: "planned" } };
  });

  press("MES");

  expect(page.text("dialog")).toContain("MESM7 from 15 Mar");
});

test("a roll that waits is asked for, and the sheet does not hide the answer", () => {
  react(() => {
    if (market.value === null) return;
    market.value = { ...market.value, roll: { date: "2027-03-15", next: "MESM7", state: "waiting" } };
  });
  press("MES");

  press("Roll to MESM7 now");

  expect(server.calls).toEqual(["roll MES"]);
  expect(isOpen()).toBe(false);
});

test("Done, the back gesture and a tap on the chart above close it", () => {
  press("MES");
  press("Done");
  expect(isOpen()).toBe(false);

  press("MES");
  react(() => page.get<HTMLDialogElement>("dialog").close());
  expect(isOpen()).toBe(false);
});

test("a phone that may only look finds there what has to be done about it, with its own address", () => {
  react(() => {
    if (hello.value !== null) hello.value = { ...hello.value, canTrade: false, address: "192.168.1.20" };
  });

  press("MES");

  expect(page.text(".sheet-view-only")).toBe("View only. To trade here add 192.168.1.20 to server.trading_clients in config/app.json.");
});

test("a phone that may trade is told nothing of the kind", () => {
  press("MES");

  expect(page.text("dialog")).not.toContain("View only");
});

test("a simulation is not taken for the market", () => {
  expect(page.text("header")).toContain("Simulation");
});

test("before the server has greeted there is nothing to choose", () => {
  react(() => {
    hello.value = null;
    market.value = null;
    isGreeted.value = false;
  });

  expect(page.all("header button")).toHaveLength(0);
  react(() => page.get("header").click());
  expect(isOpen()).toBe(false);
});
