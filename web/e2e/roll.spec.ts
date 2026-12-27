import { Desk, gaps } from "./desk.ts";
import { expect, test } from "./simulator.ts";

const SWITCH = Date.UTC(2027, 2, 14, 22, 0);

test.use({ simulatorOptions: { startAt: "2027-03-14T21:59:35Z" } });

test("the chart goes over to the next contract without a hole or a jump", async ({ page, simulator }) => {
  const desk = await Desk.open(page, simulator.url);
  expect(await desk.contract()).toBe("MESH7");
  await expect(page.getByText(/MESM7 from 15 Mar/)).toBeVisible();

  await expect.poll(() => desk.contract(), { timeout: 45_000 }).toBe("MESM7");
  await desk.isLive();

  const bars = await desk.bars();
  expect(gaps(bars)).toEqual([]);
  const around = bars.filter((bar) => Math.abs(bar.time * 1000 - SWITCH) < 86_400_000);
  const jumps = around.slice(1).map((bar, index) => Math.abs(bar.open - (around[index]?.close ?? bar.open)));
  expect(Math.max(...jumps)).toBeLessThan(60);
});

test("the roll waits for an open position and can then be done by hand", async ({ page, simulator }) => {
  const desk = await Desk.open(page, simulator.url);
  await desk.buyOne();

  const roll = page.getByRole("button", { name: "Roll to MESM7 now" });
  await expect(roll).toBeVisible({ timeout: 45_000 });
  expect(await desk.contract()).toBe("MESH7");

  await desk.press(/^Close/);
  await desk.flatAndQuiet();
  if (await roll.isVisible()) await roll.click();
  await expect.poll(() => desk.contract()).toBe("MESM7");
});
