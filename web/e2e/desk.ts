import type { Locator, Page } from "@playwright/test";
import type { Bar } from "../src/data/types.ts";
import type { Trade } from "../src/protocol.ts";
import { expect } from "./simulator.ts";

/** Longer than a key of the panel needs to settle. */
export const AIM_MS = 400;

/** What the page tells about itself while the market is simulated. */
interface Inside {
  readonly live: {
    readonly store: { readonly bars: readonly Bar[] };
    readonly bars: Readonly<Record<"5m" | "15m" | "1h", { readonly bars: readonly Bar[] }>>;
  };
  readonly state: {
    readonly connection: { readonly value: string };
    readonly lastPrice: { readonly value: number | null };
    readonly market: { readonly value: { readonly symbol: string; readonly contract: { readonly name: string } } | null };
    readonly trade: { readonly value: Trade | null };
  };
}

declare global {
  interface Window {
    readonly __pachart?: Inside;
  }
}

/** The page as a trader uses it. */
export class Desk {
  readonly panel: Locator;

  constructor(readonly page: Page) {
    this.panel = page.locator("aside.panel");
  }

  static async open(page: Page, url: string): Promise<Desk> {
    const desk = new Desk(page);
    await page.goto(url);
    await desk.isLive();
    return desk;
  }

  /** The bars are there and the connection is up. */
  async isLive(): Promise<void> {
    await expect
      .poll(() => this.page.evaluate(() => {
        const inside = window.__pachart;
        return inside?.state.connection.value === "live" && inside.live.store.bars.length > 0;
      }))
      .toBe(true);
  }

  key(name: string | RegExp): Locator {
    return this.panel.getByRole("button", { name });
  }

  /** Aims and presses as a person does: the panel ignores a press on a key that has only just come or moved. */
  async press(name: string | RegExp, { times = 1 } = {}): Promise<void> {
    const key = this.key(name).first();
    await expect(key).toBeEnabled();
    await key.hover();
    await this.page.waitForTimeout(AIM_MS);
    await key.click({ clickCount: times });
  }

  async bars(frame: "5m" | "15m" | "1h" = "5m"): Promise<readonly Bar[]> {
    return await this.page.evaluate((wanted) => {
      const inside = window.__pachart;
      if (inside === undefined) throw new Error("the page does not show its inside");
      return wanted === "5m" ? inside.live.store.bars : inside.live.bars[wanted].bars;
    }, frame);
  }

  async trade(): Promise<Trade | null> {
    return await this.page.evaluate(() => window.__pachart?.state.trade.value ?? null);
  }

  async symbol(): Promise<string> {
    return await this.page.evaluate(() => window.__pachart?.state.market.value?.symbol ?? "");
  }

  /** The name of the contract on the chart. */
  async contract(): Promise<string> {
    return await this.page.evaluate(() => window.__pachart?.state.market.value?.contract.name ?? "");
  }

  async stopPrice(): Promise<number | null> {
    const trade = await this.trade();
    return trade?.groups[0]?.legs.find((leg) => leg.role === "stop")?.price ?? null;
  }

  /** The prices of all waiting entries, in ticks. */
  async entries(): Promise<readonly number[]> {
    const legs = (await this.trade())?.groups.flatMap((group) => group.legs) ?? [];
    return legs.flatMap((leg) => (leg.role === "entry" && leg.price !== null ? [leg.price] : []));
  }

  async lastPrice(): Promise<number> {
    const price = await this.page.evaluate(() => window.__pachart?.state.lastPrice.value ?? null);
    if (price === null) throw new Error("no price yet");
    return price;
  }

  /** Buys one contract at the market and waits until its stop is working. */
  async buyOne(): Promise<void> {
    await this.press(/^Buy, /);
    await expect.poll(() => this.position()).toBe(1);
    await expect.poll(() => this.stopPrice()).not.toBeNull();
  }

  /** The signed quantity of the only position, 0 when flat. */
  async position(): Promise<number> {
    const trade = await this.trade();
    return trade?.positions.reduce((sum, item) => sum + item.quantity, 0) ?? 0;
  }

  async working(): Promise<number> {
    const trade = await this.trade();
    return trade?.groups.reduce((sum, group) => sum + group.legs.length, 0) ?? 0;
  }

  async flatAndQuiet(): Promise<void> {
    await expect.poll(() => this.position()).toBe(0);
    await expect.poll(() => this.working()).toBe(0);
  }
}

/** Every pair of neighbours is one bar apart; the simulated market never closes. */
export function gaps(bars: readonly Bar[]): readonly number[] {
  return bars.slice(1).flatMap((bar, index) => (bar.time - (bars[index]?.time ?? 0) === 300 ? [] : [bar.time]));
}
