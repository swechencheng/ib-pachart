import type { CDPSession, Locator, Page } from "@playwright/test";

export interface Spot {
  readonly x: number;
  readonly y: number;
}

const STEPS = 12;
const STEP_MS = 16;

/** One finger on the glass that can stay there and move, as the browser of a phone reports it. Playwright only taps. */
export class Finger {
  readonly #session: CDPSession;

  private constructor(session: CDPSession) {
    this.#session = session;
  }

  static async on(page: Page): Promise<Finger> {
    return new Finger(await page.context().newCDPSession(page));
  }

  async press(spot: Spot): Promise<void> {
    await this.#session.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [spot] });
  }

  async lift(): Promise<void> {
    await this.#session.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
  }

  /** Pulls up or down from here, not faster than a hand, and lets go. */
  async pull({ x, y }: Spot, dy: number): Promise<void> {
    await this.press({ x, y });
    for (let step = 1; step <= STEPS; step += 1) {
      await new Promise((done) => setTimeout(done, STEP_MS));
      await this.#session.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x, y: y + (dy * step) / STEPS }] });
    }
    await this.lift();
  }
}

export async function middleOf(item: Locator): Promise<Spot> {
  const box = await item.boundingBox();
  if (box === null) throw new Error("nothing to put the finger on");
  return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
}
