import type { Locator } from "@playwright/test";
import { AIM_MS, Desk } from "./desk.ts";
import { expect, test } from "./simulator.ts";

test("two losing trades stop new entries until the trader says to go on", async ({ page, simulator }) => {
  const desk = await Desk.open(page, simulator.url);
  for (const losers of [1, 2]) {
    await desk.buyOne();
    const toStop = ((await desk.stopPrice()) ?? 0) - (await desk.lastPrice());
    await simulator.simulate("jump", { symbol: "MES", ticks: toStop - 2 });
    await desk.flatAndQuiet();
    await expect(desk.panel.getByText(new RegExp(`${losers} lost`))).toBeVisible();
  }

  await expect(desk.key(/^Buy, /)).toBeDisabled();
  await expect(desk.key(/^Sell, /)).toBeDisabled();
  await expect(desk.panel.getByRole("alert")).toContainText("2 losing trades today");

  await desk.press("Trade on today");
  await expect(desk.panel.getByText("You have lifted today's limits.")).toBeVisible();
  await desk.buyOne();
  await desk.press(/^Close$/);
  await desk.flatAndQuiet();
});

test("a stop moves further away only after a question", async ({ page, simulator }) => {
  const desk = await Desk.open(page, simulator.url);
  await desk.buyOne();
  await simulator.simulate("hold", { seconds: 60 });
  const before = (await desk.stopPrice()) ?? 0;
  const field = desk.panel.getByRole("textbox", { name: "Price of Stop 1" });
  const further = String((before - 8) / 4);
  const question = page.getByRole("dialog", { name: /Move the stop further away/ });

  await field.fill(further);
  await field.press("Enter");
  await answer(question, "Cancel");
  await expect(question).toBeHidden();
  expect(await desk.stopPrice()).toBe(before);

  await field.fill(further);
  await field.press("Enter");
  await answer(question, "Move the stop");
  await expect.poll(() => desk.stopPrice()).toBe(before - 8);
});

test("a position and its stop outlive a crash of the program", async ({ page, simulator }) => {
  const desk = await Desk.open(page, simulator.url);
  await desk.buyOne();
  const stop = await desk.stopPrice();

  await simulator.stop("SIGKILL");
  await expect.poll(() => page.evaluate(() => window.__pachart?.state.connection.value)).not.toBe("live");
  await expect(desk.key(/^Close$/)).toBeDisabled();
  await simulator.run();
  await desk.isLive();

  await expect.poll(() => desk.position()).toBe(1);
  await expect.poll(() => desk.stopPrice()).toBe(stop);
  await desk.press(/^Close$/);
  await desk.flatAndQuiet();
});

test("orders that the ledger does not know any more are told, and gone when the trader says so", async ({ page, simulator }) => {
  const desk = await Desk.open(page, simulator.url);
  await desk.press("Order at a price");
  await desk.panel.getByRole("textbox", { name: "Price of the order" }).fill(String((await desk.lastPrice()) / 4 - 50));
  await desk.press("Buy limit");
  await expect.poll(async () => (await desk.trade())?.groups[0]?.legs.map((leg) => leg.status)).toEqual(["working", "held", "held"]);

  await simulator.stop();
  simulator.forgetOrders();
  await simulator.run();
  await desk.isLive();

  const alert = desk.panel.getByRole("alert").filter({ hasText: "the ledger does not know them" });
  await expect(alert).toContainText(/^MES entry [\d.]+, target [\d.]+ and stop [\d.]+ are alive at the broker/);
  await desk.press("Cancel them");
  await answer(page.getByRole("dialog", { name: /Remove the orders/ }), "Remove the orders");
  await expect(alert).toHaveCount(0);
  await expect.poll(async () => (await desk.trade())?.alerts).toEqual([]);
});

test("a trade that was closed in another program is booked at the price of the trader, and its orders go", async ({ page, simulator }) => {
  const desk = await Desk.open(page, simulator.url);
  await desk.buyOne();
  await simulator.simulate("hold", { seconds: 120 });
  const bought = (await desk.trade())?.fills[0]?.price ?? 0;

  await simulator.simulate("elsewhere", { symbol: "MES", quantity: -1 });

  const alert = desk.panel.getByRole("alert").filter({ hasText: /^The account holds 0 MES\w\d, this desk 1: the stop and the target still work/ });
  await expect(alert).toBeVisible(); // after 5 s: a difference has to last before it is told
  await desk.press("It was closed elsewhere");
  await desk.panel.getByRole("textbox", { name: "Price at which it was closed" }).fill(String((bought + 20) / 4));
  await desk.press("Book it and cancel its orders");

  await desk.flatAndQuiet();
  await expect(alert).toHaveCount(0);
  await expect(desk.panel.getByText("Today, 1 trade")).toBeVisible();
  const day = (await desk.trade())?.day;
  expect(day).toMatchObject({ trades: 1, losers: 0 });
  expect((day?.realized ?? 0) + (day?.commission ?? 0)).toBeCloseTo(20 * 1.25);
});

test("a stop entry that the market has left behind cannot be sent until the price is back", async ({ page, simulator }) => {
  const desk = await Desk.open(page, simulator.url);
  const before = await desk.lastPrice();
  await simulator.simulate("jump", { symbol: "MES", ticks: 80 });
  await expect.poll(() => desk.lastPrice()).toBeGreaterThan(before + 60);
  await expect(desk.key(/^Buy stop/)).toBeDisabled();
  await expect(desk.panel.getByText(/^The market is already [\d.]+ above/)).toBeVisible();

  await simulator.simulate("jump", { symbol: "MES", ticks: -160 });
  await expect(desk.key(/^Buy stop/)).toBeEnabled();
});

test("an order that the exchange has not taken yet is told apart and can be withdrawn", async ({ page, simulator }) => {
  const desk = await Desk.open(page, simulator.url);
  await simulator.simulate("hold", { seconds: 120 });
  await simulator.simulate("asleep", { seconds: 120 });
  await desk.press(/^Sell stop/);
  const order = desk.panel.locator("section.orders");

  await expect(order.getByText("not at the exchange yet")).toBeVisible();
  await expect(order.getByRole("textbox", { name: "Price of Sell stop 1" })).toBeDisabled();
  await desk.press("Cancel Sell stop 1");
  await expect(order.getByText("cancelling")).toBeVisible();

  await simulator.simulate("asleep", { seconds: 0 });
  await desk.flatAndQuiet();
});

test("two pages show the same trade, and each of them can close it", async ({ context, page, simulator }) => {
  const first = await Desk.open(page, simulator.url);
  const second = await Desk.open(await context.newPage(), simulator.url);
  await first.buyOne();
  await expect(second.panel.getByText(/^Long 1 at /)).toBeVisible();
  await expect.poll(() => second.stopPrice()).toBe(await first.stopPrice());

  await second.press(/^Close$/);
  await first.flatAndQuiet();
  await second.flatAndQuiet();
});

test.describe("at the end of a bar", () => {
  // 25 seconds before it. The next bar begins with a rise, so it does not reach a stop right behind the low at once.
  test.use({ simulatorOptions: { startAt: "2027-01-13T16:19:35Z" } });

  test("a trailing stop goes behind the bar that has just ended", async ({ page, simulator }) => {
    const desk = await Desk.open(page, simulator.url);
    await desk.press("20 ticks");
    const before = await desk.lastPrice();
    await simulator.simulate("jump", { symbol: "MES", ticks: -80 });
    await expect.poll(() => desk.lastPrice()).toBeLessThan(before - 60);
    await desk.buyOne();
    const first = (await desk.stopPrice()) ?? 0;
    await desk.press("Trail bars");
    const running = (await desk.bars()).at(-1)?.time;

    await expect.poll(async () => (await desk.bars()).at(-1)?.time, { timeout: 40_000 }).not.toBe(running);
    const ended = (await desk.bars()).find((bar) => bar.time === running);
    expect(ended).toBeDefined();
    const behind = (ended?.low ?? 0) - 1;
    expect(behind).toBeGreaterThan(first);
    await expect.poll(() => desk.stopPrice()).toBe(behind);
  });
});

/** The keys of a question ignore a press until a person can have read it. */
async function answer(question: Locator, name: string): Promise<void> {
  const key = question.getByRole("button", { name });
  await key.hover();
  await question.page().waitForTimeout(AIM_MS);
  await key.click();
}
