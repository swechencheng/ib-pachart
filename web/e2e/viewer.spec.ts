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
