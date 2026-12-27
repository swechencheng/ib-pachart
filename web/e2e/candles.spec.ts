import { Desk, gaps } from "./desk.ts";
import { expect, test } from "./simulator.ts";

test.describe("the running candle", () => {
  test("a refresh in the middle of a bar loses nothing", async ({ page, simulator }) => {
    const desk = await Desk.open(page, simulator.url);
    await page.waitForTimeout(3000);
    const before = await desk.bars();
    const running = before.at(-1);

    const start = Date.now();
    await page.reload();
    await desk.isLive();
    const took = Date.now() - start;

    const after = await desk.bars();
    const same = after.find((bar) => bar.time === running?.time);
    expect(same?.open).toBe(running?.open);
    expect(same?.high).toBeGreaterThanOrEqual(running?.high ?? 0);
    expect(same?.low).toBeLessThanOrEqual(running?.low ?? 0);
    expect(after.length).toBeGreaterThanOrEqual(before.length);
    expect(gaps(after)).toEqual([]);
    expect(took).toBeLessThan(2000);
  });

  test("a new candle starts when the countdown is over", async ({ browser }) => {
    const { Simulator } = await import("./simulator.ts");
    const simulator = await Simulator.start({ nextBarIn: 14 });
    const page = await browser.newPage();
    try {
      const desk = await Desk.open(page, simulator.url);
      const clock = page.locator(".clock");
      const first = await desk.bars();
      await expect(clock).toHaveAttribute("data-phase", "last");
      await expect.poll(async () => (await desk.bars()).at(-1)?.time, { timeout: 25_000 }).toBe((first.at(-1)?.time ?? 0) + 300);
      await expect(clock).toHaveAttribute("data-phase", "calm");
      await expect(clock).toContainText(/4:[45]\d/);
      const closed = (await desk.bars()).at(-2);
      await page.waitForTimeout(3000);
      const later = (await desk.bars()).at(-2);
      expect(later?.time).toBe(closed?.time);
      expect(gaps(await desk.bars())).toEqual([]);
    } finally {
      await page.close();
      await simulator.end();
    }
  });

  test("the three charts agree on the price", async ({ page, simulator }) => {
    const desk = await Desk.open(page, simulator.url);
    const [five, fifteen, hour] = await page.evaluate(() => {
      const { live } = window.__pachart ?? { live: undefined };
      return (["5m", "15m", "1h"] as const).map((frame) => live?.bars[frame].bars.at(-1)?.close);
    });
    expect(fifteen).toBe(five);
    expect(hour).toBe(five);
    expect((await desk.bars("1h")).length).toBeGreaterThan(100);
  });
});

test.describe("trouble", () => {
  test("an outage of the prices is said at once, and its bars are filled in", async ({ page, simulator }) => {
    const desk = await Desk.open(page, simulator.url);
    const lamp = page.getByRole("banner").getByRole("status");
    await simulator.simulate("outage", { seconds: 6, what: "data" });
    await expect(lamp).toContainText("Gateway not connected", { timeout: 3000 });
    await expect(lamp).toContainText("Live", { timeout: 30_000 });
    expect(gaps(await desk.bars())).toEqual([]);
  });

  test("prices that stop without a word are marked as old", async ({ page, simulator }) => {
    const desk = await Desk.open(page, simulator.url);
    await simulator.simulate("silent", { seconds: 60 });
    await expect(page.locator(".stale-veil")).toContainText(/No live data since \d\d:\d\d:\d\d/, { timeout: 45_000 });
    await simulator.simulate("silent", { seconds: 0 });
    await expect(page.locator(".stale-veil")).toBeHidden();
    expect(gaps(await desk.bars())).toEqual([]);
  });

  test("a restarted server is found again without a reload", async ({ page, simulator }) => {
    const desk = await Desk.open(page, simulator.url);
    await page.evaluate(() => Object.assign(window, { mark: "same page" }));
    const before = await desk.bars();
    await simulator.stop("SIGKILL");
    await expect(page.locator(".stale-veil")).toBeVisible();
    await simulator.run();
    await desk.isLive();
    await expect(page.locator(".stale-veil")).toBeHidden();
    const after = await desk.bars();
    expect(after.find((bar) => bar.time === before.at(-1)?.time)?.open).toBe(before.at(-1)?.open);
    expect(gaps(after)).toEqual([]);
    expect(await page.evaluate(() => Reflect.get(window, "mark"))).toBe("same page");
  });
});
