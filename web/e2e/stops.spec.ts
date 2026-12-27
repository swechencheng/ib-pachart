import { Desk } from "./desk.ts";
import { expect, test } from "./simulator.ts";

test("bought at the low of the running bar, the stop is out of the noise and where the page has shown it", async ({ page, simulator }) => {
  const desk = await Desk.open(page, simulator.url);
  await simulator.simulate("hold", { seconds: 60 });
  await page.waitForTimeout(500);
  const low = Math.min(...(await desk.bars()).slice(-20).map((bar) => bar.low)) - 40;
  await simulator.simulate("jump", { symbol: "MES", ticks: low - (await desk.lastPrice()) });
  await expect.poll(() => desk.lastPrice()).toBe(low);
  expect((await desk.bars()).at(-1)?.low).toBe(low);

  const shown = await desk.aim(/^Buy, /);
  expect(low - (shown.stop ?? 0)).toBe(Math.max(20, await desk.nearest()));

  await desk.buyOne();
  expect(await desk.stopPrice()).toBe(shown.stop);
  await desk.press(/^Close$/);
  await desk.flatAndQuiet();
});

test("every index has a distance of its own, which its two contracts share and a refresh keeps", async ({ page, simulator }) => {
  const desk = await Desk.open(page, simulator.url);
  await desk.press("20 ticks");
  await desk.watch("MNQ");
  await desk.press("80 ticks");
  const field = desk.panel.getByLabel("Distance of the stop in ticks");
  await field.fill("40");
  await field.press("Enter");

  await desk.watch("NQ");
  await expect(desk.key("40 ticks")).toBeVisible();
  await desk.watch("MES");
  await expect(desk.key("20 ticks")).toBeVisible();
  await page.reload();
  await desk.isLive();
  await expect(desk.key("20 ticks")).toBeVisible();

  await desk.watch("MNQ");
  await simulator.simulate("hold", { seconds: 60 });
  await page.waitForTimeout(500);
  const shown = await desk.aim(/^Buy, /);
  expect((await desk.lastPrice()) - (shown.stop ?? 0)).toBe(40);
  await desk.buyOne();
  expect(await desk.stopPrice()).toBe(shown.stop);
  await desk.press(/^Close$/);
  await desk.flatAndQuiet();
});
