import { Desk } from "./desk.ts";
import { expect, test } from "./simulator.ts";

/** A price of MES as the page writes it. */
const written = (ticks: number): string => (ticks / 4).toFixed(2);

test("an order at a price is placed, moved and cancelled in the panel", async ({ page, simulator }) => {
  const desk = await Desk.open(page, simulator.url);
  await simulator.simulate("hold", { seconds: 60 });
  const price = (await desk.lastPrice()) - 80;
  await desk.press("Order at a price");
  await desk.panel.getByLabel("Price of the order").fill(written(price));
  await desk.press("Buy limit");
  await expect.poll(() => desk.entries()).toEqual([price]);

  const field = desk.panel.getByLabel(/^Price of Buy limit 1/);
  await field.fill(written(price - 4));
  await field.press("Enter");
  await expect.poll(() => desk.entries()).toEqual([price - 4]);

  // The field still has the focus. Another click into it begins a new price, not a figure in the middle of the old one.
  await field.click();
  await page.keyboard.type(written(price - 8));
  await page.keyboard.press("Enter");
  await expect.poll(() => desk.entries()).toEqual([price - 8]);

  await desk.press(/^Cancel Buy limit 1/);
  await desk.flatAndQuiet();
});

test("of two breakout entries the one that is filled takes the other one away", async ({ page, simulator }) => {
  const desk = await Desk.open(page, simulator.url);
  await simulator.simulate("hold", { seconds: 60 });
  await desk.press("Order at a price");
  await desk.press("Set both");
  await expect.poll(async () => (await desk.entries()).length).toBe(2);

  const upper = Math.max(...(await desk.entries()));
  await simulator.simulate("jump", { symbol: "MES", ticks: upper + 1 - (await desk.lastPrice()) });
  await expect.poll(() => desk.position()).toBe(1);
  await expect.poll(() => desk.entries()).toEqual([]);
  await expect.poll(() => desk.stopPrice()).not.toBeNull();

  await desk.press(/^Close/);
  await desk.flatAndQuiet();
});

test("Reverse turns a long position into a short one that has a stop above it", async ({ page, simulator }) => {
  const desk = await Desk.open(page, simulator.url);
  await desk.buyOne();
  await desk.press("Reverse");
  await expect.poll(() => desk.position()).toBe(-1);
  await expect(desk.panel.getByText(/^Short 1 at /)).toBeVisible();
  await expect.poll(async () => ((await desk.stopPrice()) ?? 0) > (await desk.lastPrice())).toBe(true);
  await desk.press(/^Close/);
  await desk.flatAndQuiet();
});

test("Break even waits until the market allows it and then moves the stop", async ({ page, simulator }) => {
  const desk = await Desk.open(page, simulator.url);
  await simulator.simulate("hold", { seconds: 60 });
  await desk.buyOne();
  await expect(desk.key("Break even")).toBeDisabled();

  await simulator.simulate("jump", { symbol: "MES", ticks: 12 });
  const average = (await desk.trade())?.positions[0]?.average ?? 0;
  await desk.press("Break even");
  await expect.poll(() => desk.stopPrice()).toBeGreaterThanOrEqual(average);
  await desk.press(/^Close/);
  await desk.flatAndQuiet();
});

test("an order that the broker refuses is said, and nothing stays behind", async ({ page, simulator }) => {
  const desk = await Desk.open(page, simulator.url);
  await simulator.simulate("refuse", { request: "place", count: 1 });
  await desk.press(/^Buy, /);
  await expect(page.locator(".toasts")).toContainText(/refused|rejected|declined/i);
  await desk.flatAndQuiet();
  await desk.buyOne();
});

test("without the broker nothing can be sent, and the page goes on by itself when it is back", async ({ page, simulator }) => {
  const desk = await Desk.open(page, simulator.url);
  await desk.buyOne();
  await simulator.simulate("outage", { seconds: 5, what: "orders" });
  await expect(page.getByRole("banner").getByRole("status")).toContainText("Orders not connected");
  await expect(desk.key(/^Close/).first()).toBeDisabled();
  await expect(desk.key(/^Close/).first()).toBeEnabled({ timeout: 20_000 });
  expect(await desk.position()).toBe(1);
  await desk.press(/^Close/);
  await desk.flatAndQuiet();
});
