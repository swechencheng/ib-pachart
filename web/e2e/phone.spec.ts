import { devices } from "@playwright/test";
import { Desk } from "./desk.ts";
import { expect, test } from "./simulator.ts";

const { viewport, userAgent, deviceScaleFactor, isMobile, hasTouch } = devices["Pixel 7"];
test.use({ viewport, userAgent, deviceScaleFactor, isMobile, hasTouch });

test("the phone shows one chart and the countdown, nothing else", async ({ page, simulator }) => {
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
