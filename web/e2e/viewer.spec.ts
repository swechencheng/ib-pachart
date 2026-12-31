import { Desk } from "./desk.ts";
import { expect, test } from "./simulator.ts";

test.use({
  simulatorOptions: {
    configure: (app) => ({ ...app, server: { ...app.server, trading_clients: ["192.0.2.1"] } }),
  },
});

test("a computer that is not listed sees the charts and no way to trade", async ({ page, simulator }) => {
  await Desk.open(page, simulator.url);
  await expect(page.locator(".chart")).toHaveCount(3);
  await expect(page.locator("aside.panel")).toHaveCount(0);
  await expect(page.locator(".order-chip")).toHaveCount(0);
  await expect(page.getByText(/^View only\./)).toBeVisible();
});

test("a phone that is not listed has no way to trade either, and says which address is missing", async ({ page, simulator }) => {
  await page.setViewportSize({ width: 390, height: 664 });
  await Desk.open(page, simulator.url);
  await expect(page.locator(".chart")).toHaveCount(1);
  await expect(page.locator(".trade-bar, aside.panel, .order-layer")).toHaveCount(0);

  await page.locator(".symbol-key").click();
  await expect(page.getByRole("dialog").getByText(/^View only\./)).toContainText("127.0.0.1");
});
