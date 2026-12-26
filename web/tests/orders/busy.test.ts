import { afterEach, expect, test, vi } from "vitest";
import { createBusy } from "../../src/orders/busy.ts";

const accepted = (): Promise<boolean> => Promise.resolve(true);

afterEach(() => vi.restoreAllMocks());

test("a second command for the same thing is not sent while the first is on its way, and counts as not accepted", async () => {
  const busy = createBusy();
  let answer: (isAccepted: boolean) => void = () => undefined;
  const first = busy.run(["a"], () => new Promise((resolve) => (answer = resolve)));
  const second = vi.fn(accepted);

  expect(await busy.run(["b", "a"], second)).toBe(false);
  expect(second).not.toHaveBeenCalled();
  expect([busy.has("a"), busy.has("b")]).toEqual([true, false]);

  answer(true);
  expect(await first).toBe(true);
  expect(busy.has("a")).toBe(false);
});

test("something else can be sent meanwhile", async () => {
  const busy = createBusy();
  void busy.run(["a"], () => new Promise(() => undefined));

  expect(await busy.run(["b"], accepted)).toBe(true);

  expect([busy.has("a"), busy.has("b")]).toEqual([true, false]);
});

test("a command that breaks is reported, counts as not accepted, and the next one can be sent", async () => {
  const report = vi.spyOn(console, "error").mockImplementation(() => undefined);
  const busy = createBusy();

  expect(await busy.run(["a"], () => Promise.reject(new Error("broken")))).toBe(false);

  expect(report).toHaveBeenCalledOnce();
  expect(await busy.run(["a"], accepted)).toBe(true);
});
