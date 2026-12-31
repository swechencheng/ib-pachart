import { devices } from "@playwright/test";
import { Desk } from "./desk.ts";
import { expect, test } from "./simulator.ts";

const { viewport, userAgent, deviceScaleFactor, isMobile, hasTouch } = devices["Pixel 7"];
test.use({ viewport, userAgent, deviceScaleFactor, isMobile, hasTouch });

test("the phone shows one chart and the countdown, and the panel is closed at first", async ({ page, simulator }) => {
  await Desk.open(page, simulator.url);
  await expect(page.locator(".chart")).toHaveCount(1);
  await expect(page.locator("aside.panel")).toHaveCount(0);
  await expect(page.locator(".phone-clock")).toContainText(/\d:\d\d/);
  const size = await page.evaluate(() => ({
    wide: document.documentElement.scrollWidth <= window.innerWidth,
    high: document.documentElement.scrollHeight <= window.innerHeight,
  }));
  expect(size).toEqual({ wide: true, high: true });
});

test("the files of the page arrive compressed", async ({ page, simulator }) => {
  const encodings: (string | undefined)[] = [];
  page.on("response", (answer) => {
    if (new URL(answer.url()).pathname.startsWith("/assets/")) encodings.push(answer.headers()["content-encoding"]);
  });
  await Desk.open(page, simulator.url);
  expect(encodings.length).toBeGreaterThan(1);
  expect(new Set(encodings)).toEqual(new Set(["gzip"]));
});
