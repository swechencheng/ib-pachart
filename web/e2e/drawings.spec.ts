import type { Page } from "@playwright/test";
import { Desk } from "./desk.ts";
import { expect, test } from "./simulator.ts";

/** Draws a horizontal line in the middle of the five-minute chart. */
async function drawLine(page: Page): Promise<void> {
  await page.getByRole("button", { name: "Horizontal line" }).click();
  const area = await page.locator(".chart[data-frame='5m']").boundingBox();
  if (area === null) throw new Error("no chart");
  await page.mouse.click(area.x + area.width / 2, area.y + area.height / 2);
}

const kinds = async (url: string, family: string): Promise<readonly string[]> => {
  const answer = await fetch(`${url}/api/drawings/${family}`);
  const { drawings } = (await answer.json()) as { drawings: readonly { readonly kind: string }[] };
  return drawings.map((drawing) => drawing.kind);
};

test("a drawing is kept, for MES and ES together, and other markets do not show it", async ({ browser, page, simulator }) => {
  await Desk.open(page, simulator.url);
  const erase = page.getByRole("button", { name: "Delete all drawings" });
  await expect(erase).toBeDisabled();
  await drawLine(page);
  await expect(erase).toBeEnabled();
  await expect.poll(async () => (await kinds(simulator.url, "ES")).length).toBe(1);
  expect(await kinds(simulator.url, "NQ")).toEqual([]);

  await page.reload();
  await new Desk(page).isLive();
  await expect(erase).toBeEnabled();
  await page.getByRole("button", { name: "NQ", exact: true }).click();
  await expect(erase).toBeDisabled();
  await page.getByRole("button", { name: "ES", exact: true }).click();
  await expect(erase).toBeEnabled();

  // A browser that has never been here gets it from the server.
  const context = await browser.newContext({ viewport: { width: 1512, height: 860 } });
  const other = await context.newPage();
  await Desk.open(other, simulator.url);
  await expect(other.getByRole("button", { name: "Delete all drawings" })).toBeEnabled();
  await context.close();
});

test("a drawing that is taken back is gone after a refresh too", async ({ page, simulator }) => {
  await Desk.open(page, simulator.url);
  await drawLine(page);
  await expect.poll(async () => (await kinds(simulator.url, "ES")).length).toBe(1);
  await page.keyboard.press("ControlOrMeta+z");
  await expect.poll(async () => (await kinds(simulator.url, "ES")).length).toBe(0);
  await page.reload();
  await new Desk(page).isLive();
  await expect(page.getByRole("button", { name: "Delete all drawings" })).toBeDisabled();
});
