import { theme } from "../src/theme.ts";
import { Desk, gaps } from "./desk.ts";
import { countPixels } from "./pixels.ts";
import { expect, test } from "./simulator.ts";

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
