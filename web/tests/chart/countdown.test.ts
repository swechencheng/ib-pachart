// @vitest-environment happy-dom
import { effect } from "@preact/signals";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { countdown } from "../../src/chart/countdown.ts";
import { live } from "../../src/data/live.ts";
import { SessionIndex } from "../../src/data/sessions.ts";
import { connectServer } from "../../src/net/api.ts";
import { market } from "../../src/state.ts";
import { theme } from "../../src/theme.ts";
import { openPage } from "../fake_page.ts";
import { openMarket } from "./page.ts";
import { closeStage, openStage, type Stage } from "./stage.ts";

let stage: Stage;
let stop = (): void => {};
const shown: (string | undefined)[] = [];

/** The server's clock shows so many seconds after the beginning of a bar and runs with the clock of the test. */
function watchFrom(seconds: number): void {
  const offset = (300 * 6_000_000 + seconds) * 1000 - Date.now();
  const api = { nowMs: () => Date.now() + offset };
  connectServer(api as unknown as Parameters<typeof connectServer>[0]);
  shown.length = 0;
  stop = effect(() => void shown.push(countdown.value?.text));
}

beforeEach(() => {
  stage = openStage();
  openPage();
  live.sessions.value = SessionIndex.empty;
  openMarket(true);
});
afterEach(() => {
  stop();
  closeStage();
});

test("the time changes with the seconds of the server, and a new bar begins with five minutes", () => {
  watchFrom(297.3);

  stage.frame(3700);

  expect(shown).toEqual(["0:03", "0:02", "0:01", "5:00", "4:59"]);
});

test("the last half minute is amber and the last ten seconds are red", () => {
  const colourAt = (left: number): string | undefined => {
    watchFrom(300 - left);
    const colour = countdown.value?.colour;
    stop();
    return colour;
  };

  expect([31, 30, 11, 10, 1].map(colourAt)).toEqual([theme.ink, theme.warn, theme.warn, theme.alarm, theme.alarm]);
});

test("while the market is closed there is nothing to wait for", () => {
  openMarket(false);
  watchFrom(1);
  expect(shown).toEqual([undefined]);

  openMarket(true);
  expect(shown.at(-1)).toBe("4:59");

  openMarket(false);
  expect(shown.at(-1)).toBeUndefined();
});

test("without a symbol or its hours there is no countdown", () => {
  market.value = null;

  watchFrom(1);

  expect(shown).toEqual([undefined]);
});

test("nothing runs when nobody looks", () => {
  watchFrom(10);
  expect(vi.getTimerCount()).toBe(1);

  stop();

  expect(vi.getTimerCount()).toBe(0);
});
