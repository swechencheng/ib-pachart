import type { Page } from "@playwright/test";
import { AIM_MS, Desk } from "./desk.ts";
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

test("on a laptop the position can be closed without scrolling while the ticket for a price is open", async ({ page, simulator }) => {
  await page.setViewportSize({ width: 1512, height: 760 });
  const desk = await Desk.open(page, simulator.url);
  await desk.press("Order at a price");
  await desk.buyOne();

  const [body, key] = [await page.locator(".panel-body").boundingBox(), await desk.key(/^Close$/).boundingBox()];

  if (body === null || key === null) throw new Error("there is no key to close the position");
  expect(key.y + key.height).toBeLessThanOrEqual(body.y + body.height);
});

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

test("a trade without a stop in the other account is told in the header, however little room there is", async ({ page, simulator }) => {
  const desk = await Desk.open(page, simulator.url);
  await desk.buyOne();
  await page.locator(".order-chip[data-kind='order']", { hasText: /^Stop/ }).getByRole("button").click();
  await page.waitForTimeout(AIM_MS);
  await page.getByRole("button", { name: "Remove the stop" }).click();
  await expect(desk.panel.getByText(/without a stop/)).toBeVisible();
  await page.getByRole("button", { name: /Paper account/ }).click();
  await page.waitForTimeout(AIM_MS);
  await page.getByRole("button", { name: /Hold to use/ }).click({ delay: 1300 });
  await expect.poll(async () => (await desk.trade())?.account).toBe("real");
  await simulator.simulate("outage", { seconds: 60, what: "orders" });
  await expect(page.locator(".link")).toContainText("Orders off"); // the lamp needs more room for that than for "Live"

  const header = page.locator(".header");
  const isTold = async (): Promise<boolean> => {
    const [line, note] = [await header.boundingBox(), await header.getByRole("alert").boundingBox()];
    return line !== null && note !== null && note.y >= line.y && note.y + note.height <= line.y + line.height;
  };
  for (const width of [1512, 1440, 1280, 1250, 1024, 834]) {
    await page.setViewportSize({ width, height: 800 });
    await expect.poll(isTold, { message: `at ${width} px` }).toBe(true);
  }
});
