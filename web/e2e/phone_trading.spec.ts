import { devices, type Locator, type Page } from "@playwright/test";
import { AIM_MS, Desk } from "./desk.ts";
import { Finger, middleOf } from "./finger.ts";
import { expect, test } from "./simulator.ts";

const { viewport, userAgent, deviceScaleFactor, isMobile, hasTouch } = devices["Pixel 7"];
test.use({ viewport, userAgent, deviceScaleFactor, isMobile, hasTouch });

/** The page in one hand: there is no mouse, and the panel has to be opened first. */
class Phone extends Desk {
  readonly bar: Locator;

  constructor(page: Page) {
    super(page);
    this.bar = page.locator(".trade-bar");
  }

  static override async open(page: Page, url: string): Promise<Phone> {
    const phone = new Phone(page);
    await page.goto(url);
    await phone.isLive();
    return phone;
  }

  override async press(name: string | RegExp): Promise<void> {
    const key = this.key(name).first();
    await expect(key).toBeEnabled();
    await key.scrollIntoViewIfNeeded();
    await this.page.waitForTimeout(AIM_MS);
    await key.tap();
  }

  async openPanel(): Promise<void> {
    await this.page.waitForTimeout(AIM_MS);
    await this.bar.getByRole("button", { name: "Trade" }).tap();
    await expect(this.panel).toBeVisible();
  }

  async hidePanel(): Promise<void> {
    await this.page.waitForTimeout(AIM_MS);
    await this.bar.getByRole("button", { name: "Hide" }).tap();
    await expect(this.panel).toHaveCount(0);
  }

  chip(text: RegExp): Locator {
    return this.page.locator(".order-chip").filter({ hasText: text });
  }

  /** The answer to the question whether the stop may go. */
  get yes(): Locator {
    return this.page.getByRole("dialog").getByRole("button", { name: "Remove the stop" });
  }

  async agree(): Promise<void> {
    await this.page.waitForTimeout(AIM_MS);
    await this.yes.tap();
  }
}

test("on a phone the panel opens with one tap, and a trade begins and ends with a thumb", async ({ page, simulator }) => {
  const phone = await Phone.open(page, simulator.url);
  await expect(phone.panel).toHaveCount(0);
  await expect(phone.bar).toContainText("No position");

  await phone.openPanel();
  await phone.buyOne();
  await expect(phone.bar).toContainText(/Long 1 at/);

  await phone.hidePanel();
  await expect(phone.bar).toContainText(/Long 1 at/);
  await phone.bar.getByText(/Long 1 at/).tap();
  await expect(phone.key(/^Close$/)).toBeInViewport({ ratio: 1 });
  await phone.press(/^Close$/);
  await phone.flatAndQuiet();
  await expect(phone.bar).toContainText("No position");
});

test("a finger moves the stop by its chip while the panel is open, and only the chart while it is not", async ({ page, simulator }) => {
  const phone = await Phone.open(page, simulator.url);
  const finger = await Finger.on(page);
  await simulator.simulate("hold", { seconds: 60 });
  await phone.openPanel();
  await phone.buyOne();
  const bought = (await phone.stopPrice()) ?? 0;
  const [chart, chip] = await Promise.all([page.locator(".chart"), phone.chip(/^Stop 1/)].map((item) => item.boundingBox()));
  expect((chip?.x ?? 0) + (chip?.width ?? 0)).toBeLessThan((chart?.width ?? 0) / 2); // the newest bars are on the right
  await expect(phone.chip(/^Stop 1/).getByRole("button")).toBeVisible();

  await finger.pull(await middleOf(phone.chip(/^Stop 1/)), -12);
  await expect.poll(() => phone.stopPrice()).toBeGreaterThan(bought);
  const moved = await phone.stopPrice();

  await phone.hidePanel();
  await expect(phone.chip(/^Stop 1/).getByRole("button")).toBeHidden();
  await finger.pull(await middleOf(phone.chip(/^Stop 1/)), -40);
  await page.waitForTimeout(AIM_MS);
  expect(await phone.stopPrice()).toBe(moved);
});

test("a message lies neither on the keys of the orders nor on the countdown", async ({ page, simulator }) => {
  await page.setViewportSize({ width: 375, height: 640 });
  const phone = await Phone.open(page, simulator.url);
  await simulator.simulate("hold", { seconds: 60 });
  await phone.openPanel();
  await phone.buyOne();
  await expect(page.locator(".toast").first()).toBeVisible();

  const covered = await page.locator(".order-chip-key, .phone-clock").evaluateAll((parts) =>
    parts.flatMap((part) => {
      const { left, top, width, height } = part.getBoundingClientRect();
      const above = document.elementFromPoint(left + width / 2, top + height / 2);
      return above?.closest(".toast") ? [part.className] : [];
    }),
  );
  expect(await page.locator(".order-chip-key").count()).toBeGreaterThan(1);
  expect(await page.locator(".toast").count()).toBeGreaterThan(0);
  expect(covered).toEqual([]);
});

test("whoever scrolls the panel with the thumb on an order key sends nothing", async ({ page, simulator }) => {
  await page.setViewportSize({ width: 390, height: 600 });
  const phone = await Phone.open(page, simulator.url);
  const finger = await Finger.on(page);
  await phone.openPanel();
  await page.waitForTimeout(AIM_MS);

  await finger.pull(await middleOf(phone.key(/^Buy stop, /)), -80);
  await expect.poll(() => phone.panel.locator(".panel-body").evaluate((body) => body.scrollTop)).toBeGreaterThan(20);
  await page.waitForTimeout(AIM_MS);
  expect(await phone.working()).toBe(0);
  expect(await phone.position()).toBe(0);

  await phone.buyOne();
});

test("the real account wants a held key on a phone too, and then the page has a red frame", async ({ page, simulator }) => {
  const phone = await Phone.open(page, simulator.url);
  const finger = await Finger.on(page);
  await phone.bar.getByRole("button", { name: "Paper account" }).tap();
  const key = page.getByRole("dialog").getByRole("button", { name: /^Hold/ });
  await expect(key).toBeInViewport({ ratio: 1 });
  await page.waitForTimeout(AIM_MS);

  await key.tap();
  expect((await phone.trade())?.account).toBe("paper");
  await finger.press(await middleOf(key));
  await expect.poll(async () => (await phone.trade())?.account).toBe("real");
  await finger.lift();

  await expect(phone.bar.getByRole("button", { name: "Real account" })).toBeVisible();
  await expect(page.locator(".shell")).toHaveAttribute("data-account", "real");
});

test("an order gets another price with the keyboard on the screen, which has no Enter", async ({ page, simulator }) => {
  const phone = await Phone.open(page, simulator.url);
  await simulator.simulate("hold", { seconds: 60 });
  await phone.openPanel();
  await phone.buyOne();
  const bought = (await phone.stopPrice()) ?? 0;

  const field = phone.panel.getByLabel(/^Price of Stop 1/);
  await field.scrollIntoViewIfNeeded();
  await field.tap();
  await field.fill(((bought + 4) / 4).toFixed(2));
  await field.blur();
  await expect.poll(() => phone.stopPrice()).toBe(bought + 4);
});

test("what scrolls on a phone can only be pulled up and down: Safari would zoom it, and nothing else could undo that", async ({ page, simulator }) => {
  const phone = await Phone.open(page, simulator.url);
  const loose = (): Promise<readonly string[]> =>
    page.locator(".shell *").evaluateAll((parts) =>
      parts.flatMap((part) => {
        const { overflowY, touchAction } = getComputedStyle(part);
        return /auto|scroll/.test(overflowY) && !/^(none|pan-y)$/.test(touchAction) ? [part.className] : [];
      }),
    );
  await phone.openPanel();
  await phone.buyOne();
  await phone.press(/^Today, /);
  await expect(phone.panel.getByText("Bought 1 MES")).toBeVisible();

  await phone.chip(/^Stop 1/).getByRole("button").tap();
  await expect(phone.yes).toBeInViewport({ ratio: 1 });
  expect(await loose()).toEqual([]);

  await phone.agree();
  await expect(phone.panel.getByText(/without a stop/)).toBeVisible();
  expect(await loose()).toEqual([]);
});

test("a position without a stop is told in whole words on every phone, also while the panel is closed", async ({ page, simulator }) => {
  const phone = await Phone.open(page, simulator.url);
  await phone.openPanel();
  await phone.buyOne();
  await phone.chip(/^Stop 1/).getByRole("button").tap();
  await phone.agree();
  await phone.hidePanel();

  const note = phone.bar.getByText(/without a stop/);
  for (const [width, height] of [[320, 568], [390, 664], [667, 331], [844, 340]] as const) {
    await page.setViewportSize({ width, height });
    await expect(note).toBeVisible();
    const cut = await note.evaluate((part) => Math.max(part.scrollWidth - part.clientWidth, part.scrollHeight - part.clientHeight));
    expect(cut, `on ${width} x ${height}`).toBeLessThanOrEqual(1);
  }
});

for (const { name, width, height } of [
  { name: "a small phone", width: 360, height: 600 },
  { name: "a phone held sideways", width: 839, height: 360 },
  { name: "a small phone held sideways", width: 640, height: 320 },
]) {
  test(`on ${name} nothing overflows, and chart, panel and line share the screen`, async ({ page, simulator }) => {
    await page.setViewportSize({ width, height });
    const phone = await Phone.open(page, simulator.url);
    await phone.openPanel();
    await phone.buyOne();

    const boxes = await Promise.all([page.locator(".chart"), phone.panel, phone.bar].map((item) => item.boundingBox()));
    for (const box of boxes) {
      expect(box?.width).toBeGreaterThan(180);
      expect((box?.x ?? 0) + (box?.width ?? 0)).toBeLessThanOrEqual(width);
      expect((box?.y ?? 0) + (box?.height ?? 0)).toBeLessThanOrEqual(height);
    }
    expect(boxes[0]?.height).toBeGreaterThan(150);
    const size = await page.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.scrollHeight]);
    expect(size).toEqual([width, height]);
  });
}
