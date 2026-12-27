import type { Page } from "@playwright/test";
import { Desk } from "./desk.ts";
import { expect, test } from "./simulator.ts";

/** Boxes in the order chart of five minutes, fifteen minutes, one hour. */
async function charts(page: Page): Promise<readonly { x: number; y: number; width: number; height: number }[]> {
  const boxes = await page.locator(".chart").evaluateAll((found) =>
    found.map((item) => {
      const { x, y, width, height } = item.getBoundingClientRect();
      return { x, y, width, height, isMain: item.matches("[data-frame='5m']") };
    }),
  );
  return [...boxes].sort((a, b) => Number(b.isMain) - Number(a.isMain) || a.y - b.y);
}

for (const [width, height] of [[1024, 768], [1280, 720], [1512, 860], [1920, 1080], [2560, 1300]] as const) {
  test(`at ${width} x ${height} the side charts fill the left third and nothing overflows`, async ({ page, simulator }) => {
    await page.setViewportSize({ width, height });
    await Desk.open(page, simulator.url);

    const [five, fifteen, hour] = await charts(page);
    if (five === undefined || fifteen === undefined || hour === undefined) throw new Error("a chart is missing");
    const share = fifteen.width / (fifteen.width + five.width);
    expect(share).toBeGreaterThan(0.3);
    expect(share).toBeLessThan(0.36);
    expect(Math.abs(fifteen.height - hour.height)).toBeLessThan(4);
    expect(fifteen.x).toBeLessThan(five.x);
    expect(fifteen.y).toBeLessThan(hour.y);

    const page_ = await page.evaluate(() => ({
      wide: document.documentElement.scrollWidth <= window.innerWidth,
      high: document.documentElement.scrollHeight <= window.innerHeight,
    }));
    expect(page_).toEqual({ wide: true, high: true });
  });
}

test("the message of a fill covers neither the newest bar nor the stop and the target beside it", async ({ page, simulator }) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  const desk = await Desk.open(page, simulator.url);
  await desk.buyOne();

  const message = await page.locator(".toast", { hasText: "filled" }).boundingBox();
  const chips = await page.locator(".order-chip[data-kind='order']:visible").evaluateAll((found) => found.map((chip) => chip.getBoundingClientRect().left));
  if (message === null) throw new Error("the fill is not told");
  expect(chips.length).toBeGreaterThanOrEqual(2);
  expect(message.x + message.width).toBeLessThan(Math.min(...chips));
});
