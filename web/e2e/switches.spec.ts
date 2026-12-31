import type { Page } from "@playwright/test";
import { theme } from "../src/theme.ts";
import { Desk, gaps } from "./desk.ts";
import { countPixels } from "./pixels.ts";
import { expect, test } from "./simulator.ts";

type Listening = typeof globalThis & { painted: string[] };

/** From the next page on every text is written down that is painted on a canvas. */
async function listenToCanvases(page: Page): Promise<void> {
  await page.addInitScript(() => {
    const painted: string[] = [];
    (globalThis as Listening).painted = painted;
    const { fillText } = CanvasRenderingContext2D.prototype;
    CanvasRenderingContext2D.prototype.fillText = function (text, ...place) {
      painted.push(text);
      fillText.call(this, text, ...place);
    };
  });
}
const paintedTexts = (page: Page): Promise<string[]> => page.evaluate(() => (globalThis as Listening).painted);
/** Prices have decimals and times a colon: only the bar count writes whole numbers. */
const barNumbers = async (page: Page): Promise<string[]> => (await paintedTexts(page)).filter((text) => /^\d+$/.test(text));

test("a level that is switched off leaves the chart and stays away after a refresh", async ({ page, simulator }) => {
  await Desk.open(page, simulator.url);
  const chart = page.locator(".chart[data-frame='5m']");
  const keys = page.getByRole("group", { name: "Yesterday" }).getByRole("button");
  await expect(keys).toHaveCount(3);
  await expect.poll(() => countPixels(chart, theme.yesterday)).toBeGreaterThan(100);

  for (const key of await keys.all()) await key.click();
  await expect.poll(() => countPixels(chart, theme.yesterday)).toBe(0);

  await page.reload();
  await new Desk(page).isLive();
  for (const key of await keys.all()) await expect(key).toHaveAttribute("aria-pressed", "false");
  expect(await countPixels(chart, theme.yesterday)).toBe(0);
});

test("the bars are counted below their lows; switched off, the numbers stay away after a refresh", async ({ page, simulator }) => {
  await listenToCanvases(page);
  await Desk.open(page, simulator.url);
  const key = page.getByRole("button", { name: "Bar count" });
  await expect.poll(() => barNumbers(page)).toEqual(expect.arrayContaining(["2", "12", "22"]));

  await key.click();
  await page.reload();
  await new Desk(page).isLive();

  await expect(key).toHaveAttribute("aria-pressed", "false");
  await expect.poll(async () => (await paintedTexts(page)).length).toBeGreaterThan(100);
  expect(await barNumbers(page)).toEqual([]);
});

test("the average of twenty bars cannot be switched off", async ({ page, simulator }) => {
  await Desk.open(page, simulator.url);
  await expect(page.locator(".chart[data-frame='5m']").getByText("EMA 20")).toBeVisible();
  await expect(page.getByRole("button", { name: /EMA/ })).toHaveCount(0);
});

test("the regular hours stay chosen after a refresh", async ({ page, simulator }) => {
  await Desk.open(page, simulator.url);
  const regular = page.getByRole("button", { name: "Regular hours" });
  await regular.click();
  await expect(regular).toHaveAttribute("aria-pressed", "true");
  await page.reload();
  await new Desk(page).isLive();
  await expect(regular).toHaveAttribute("aria-pressed", "true");
});

test("every symbol is on the charts within a second, and a new tab begins with MES", async ({ context, page, simulator }) => {
  const desk = await Desk.open(page, simulator.url);
  for (const symbol of ["ES", "MNQ", "NQ", "MES"]) {
    const start = performance.now();
    await page.getByRole("button", { name: symbol, exact: true }).click();
    await expect.poll(() => desk.contract(), { intervals: [20] }).toBe(`${symbol}H7`);
    expect(performance.now() - start).toBeLessThan(1000);
    expect(gaps(await desk.bars())).toEqual([]);
    expect((await desk.bars()).length).toBeGreaterThan(1000);
  }

  await page.getByRole("button", { name: "NQ", exact: true }).click();
  await expect.poll(() => desk.symbol()).toBe("NQ");
  await page.reload();
  await desk.isLive();
  expect(await desk.symbol()).toBe("NQ");
  const another = await Desk.open(await context.newPage(), simulator.url);
  expect(await another.symbol()).toBe("MES");
});
