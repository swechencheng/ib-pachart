import { expect, test } from "vitest";
import { createClock } from "../../src/net/clock.ts";

/** A device whose clock only runs when the test says so, and a server whose clock is `ahead` of it. */
function world(ahead = 1_799_200_000_000) {
  let device = 1000;
  const clock = createClock(() => device);
  return {
    clock,
    ahead,
    pass(ms: number): void {
      device += ms;
    },
    truth(): number {
      return device + this.ahead;
    },
    /** A message that the server wrote `age` ms ago. */
    written(age: number): number {
      return this.truth() - age;
    },
    /** A ping that needs `out` ms to the server and `back` ms home. */
    ping(out: number, back: number): void {
      const sentAt = device;
      device += out;
      const answered = this.truth();
      device += back;
      clock.measured(sentAt, answered);
    },
    error(): number {
      return clock.nowMs() - this.truth();
    },
  };
}

test("until the server has spoken the clock of the device counts", () => {
  expect(Math.abs(createClock().nowMs() - Date.now())).toBeLessThan(50);
});

test("the greeting counts until the first ping is answered", () => {
  const page = world();
  page.clock.greeted(page.written(30));
  expect(page.error()).toBe(-30);

  page.ping(10, 10);

  expect(page.error()).toBe(0);
});

test("the ping with the shortest round trip decides", () => {
  const page = world();
  page.clock.greeted(page.written(0));

  page.ping(5, 80);
  expect(page.error()).toBeCloseTo(-37.5);
  page.ping(4, 6);
  page.pass(5000);
  page.ping(90, 5);

  expect(page.error()).toBeCloseTo(-1);
});

test("only the last ten pings count", () => {
  const page = world();
  page.clock.greeted(page.written(0));
  page.ping(1, 1);
  for (let count = 0; count < 9; count += 1) page.ping(10, 30);
  expect(page.error()).toBeCloseTo(0);

  page.ping(10, 30);

  expect(page.error()).toBeCloseTo(-10);
});

test("a correction never turns the time back, it stands still for a moment", () => {
  const page = world();
  page.clock.greeted(page.written(0));
  page.ping(85, 5);
  const before = page.clock.nowMs();

  page.ping(3, 3);

  expect(page.clock.nowMs()).toBe(before);
  page.pass(100);
  expect(page.error()).toBeCloseTo(0);
});

test("after the device has slept the first ping that contradicts the older ones counts alone", () => {
  const page = world();
  page.clock.greeted(page.written(0));
  for (let count = 0; count < 10; count += 1) page.ping(1, 1);

  page.ahead += 3_600_000;
  page.ping(20, 40);

  expect(page.error()).toBeCloseTo(-10);
  page.ping(2, 2);
  expect(page.error()).toBeCloseTo(0);
});

test("no message comes from the future: the clock follows it and wants to be measured again", () => {
  const page = world();
  page.clock.greeted(page.written(0));
  page.ping(1, 1);
  expect(page.clock.heard(page.written(20))).toBe(false);
  expect(page.clock.heard(page.written(9000))).toBe(false);

  page.ahead += 60_000;

  expect(page.clock.heard(page.written(20))).toBe(true);
  expect(page.error()).toBeCloseTo(-20);
});

test("a new connection keeps what was measured, a greeting is less exact", () => {
  const page = world();
  page.clock.greeted(page.written(0));
  page.ping(1, 1);
  page.pass(60_000);

  page.clock.greeted(page.written(400));

  expect(page.error()).toBeCloseTo(0);
});

test.each([-3_600_000, 3_600_000])("a server whose clock was set by %i ms is followed at once", (change) => {
  const page = world();
  page.clock.greeted(page.written(0));
  page.ping(1, 1);

  page.ahead += change;
  page.clock.greeted(page.written(25));

  expect(page.error()).toBeCloseTo(-25);
});

test("on a jumpy line the time stays close to the truth and never runs backwards", () => {
  const page = world();
  let seed = 5;
  const random = (): number => (seed = (seed * 48_271) % 2_147_483_647) / 2_147_483_647;
  page.clock.greeted(page.written(60));
  let last = page.clock.nowMs();

  for (let count = 0; count < 400; count += 1) {
    page.ping(2 + 120 * random() ** 3, 2 + 120 * random() ** 3);
    for (let step = 0; step < 5; step += 1) {
      const now = page.clock.nowMs();
      expect(now).toBeGreaterThanOrEqual(last);
      expect(Math.abs(now - page.truth())).toBeLessThan(count < 10 ? 125 : 40);
      last = now;
      page.pass(1000 * random());
    }
  }
});
