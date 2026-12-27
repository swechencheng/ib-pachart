import { Desk } from "./desk.ts";
import { expect, test } from "./simulator.ts";

test("buys at market, protects the position and closes it", async ({ page, simulator }) => {
  const desk = await Desk.open(page, simulator.url);
  await desk.buyOne();
  await expect(desk.panel.getByText(/^Long 1 at /)).toBeVisible();
  await expect.poll(async () => (await desk.trade())?.groups[0]?.legs.map((leg) => leg.role).sort()).toEqual(["stop", "target"]);
  await desk.press(/^Close/);
  await desk.flatAndQuiet();
  await expect(desk.panel.getByText(/Today, 1 trade/)).toBeVisible();
});

test("a stop entry waits on the chart and is cancelled there", async ({ page, simulator }) => {
  const desk = await Desk.open(page, simulator.url);
  await simulator.simulate("hold", { seconds: 60 });
  await desk.press(/^Buy stop/);
  const chip = page.locator(".order-chip", { hasText: "Buy stop" });
  await expect(chip).toBeVisible();
  await chip.getByRole("button", { name: /Cancel/ }).click();
  await desk.flatAndQuiet();
});

test("two quick presses send one order", async ({ page, simulator }) => {
  const desk = await Desk.open(page, simulator.url);
  await simulator.simulate("hold", { seconds: 60 });
  await desk.press(/^Buy stop/, { times: 2 });
  await expect.poll(() => desk.working()).toBeGreaterThan(0);
  await page.waitForTimeout(1500);
  expect((await desk.trade())?.groups.length).toBe(1);
});

test("arms an entry for the end of the bar and takes it back", async ({ page, simulator }) => {
  const desk = await Desk.open(page, simulator.url);
  await desk.press(/^Buy at close/);
  await expect(desk.key(/Armed to buy/)).toBeVisible();
  expect(await desk.working()).toBe(0);
  await desk.press(/Armed to buy/);
  await expect.poll(async () => (await desk.trade())?.armed.length).toBe(0);
});

test("drags a stop to another price", async ({ page, simulator }) => {
  const desk = await Desk.open(page, simulator.url);
  await desk.buyOne();
  await simulator.simulate("hold", { seconds: 60 });
  const before = await desk.stopPrice();
  const chip = page.locator(".order-chip", { hasText: /^Stop/ });
  const box = await chip.boundingBox();
  if (box === null) throw new Error("no stop on the chart");
  const [x, y] = [box.x + 12, box.y + box.height / 2];
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x, y - 12, { steps: 6 });
  await page.mouse.up();
  await expect.poll(() => desk.stopPrice()).toBeGreaterThan(before ?? 0);
  await desk.press(/^Close/);
  await desk.flatAndQuiet();
});

test("closes when the market jumps over the stop, and says why", async ({ page, simulator }) => {
  const desk = await Desk.open(page, simulator.url);
  await desk.buyOne();
  const beyond = ((await desk.stopPrice()) ?? 0) - 60 - (await desk.lastPrice());
  await simulator.simulate("jump", { symbol: "MES", ticks: beyond });
  await expect(page.locator(".toasts")).toContainText(/MES closed at [\d.]+: the market had jumped over its stop/);
  await desk.flatAndQuiet();
  await expect.poll(async () => (await desk.trade())?.alerts).toEqual([]);
});

test("the real account needs a held key and looks different", async ({ page, simulator }) => {
  const desk = await Desk.open(page, simulator.url);
  await page.getByRole("button", { name: /Paper account/ }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("Trade the real account?");
  await dialog.getByRole("button", { name: /Hold to use/ }).click();
  await expect(dialog).toBeVisible();
  const hold = await dialog.getByRole("button", { name: /Hold to use/ }).boundingBox();
  if (hold === null) throw new Error("no key to hold");
  await page.mouse.move(hold.x + hold.width / 2, hold.y + hold.height / 2);
  await page.mouse.down();
  await page.waitForTimeout(1300);
  await page.mouse.up();
  await expect(dialog).toBeHidden();
  await expect(page.getByRole("button", { name: /Real account/ })).toBeVisible();
  await expect(page).toHaveTitle(/^REAL /);
  expect((await desk.trade())?.account).toBe("real");
});
