import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { createWorker, type Job } from "../../src/draw/worker.ts";

beforeEach(() => vi.useFakeTimers());

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

const quiet = { onTrouble: () => undefined, onRelief: () => undefined };

test("a job that breaks off is written down and tried again", async () => {
  const log = vi.spyOn(console, "error").mockImplementation(() => undefined);
  const job = vi.fn<Job>().mockRejectedValueOnce(new Error("fault")).mockResolvedValue(true);
  const worker = createWorker({ next: () => (job.mock.settledResults.at(-1)?.type === "fulfilled" ? null : job), ...quiet });

  worker.start();
  await vi.advanceTimersByTimeAsync(1000);

  expect(job).toHaveBeenCalledTimes(2);
  expect(log).toHaveBeenCalledOnce();
  expect(worker.isBusy()).toBe(false);
});

test("a second start waits for the job that is running", async () => {
  let finish: (isDone: boolean) => void = () => undefined;
  const job = vi.fn<Job>(() => new Promise((resolve) => (finish = resolve)));
  const worker = createWorker({ next: () => (job.mock.settledResults[0]?.type === "fulfilled" ? null : job), ...quiet });

  worker.start();
  worker.start();
  expect(worker.isBusy()).toBe(true);
  finish(true);
  await vi.advanceTimersByTimeAsync(5000);

  expect(job).toHaveBeenCalledOnce();
});
