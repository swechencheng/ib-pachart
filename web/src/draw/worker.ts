/** Does one job at a time. A job that fails comes again after a pause, and every pause is longer than the last one. */

/** False when it has to be tried again. */
export type Job = () => Promise<boolean>;

export interface WorkerOptions {
  /** What there is to do, null when there is nothing. */
  readonly next: () => Job | null;
  /** It has been failing for half a minute. */
  readonly onTrouble: () => void;
  /** Everything is done again, after `onTrouble`. */
  readonly onRelief: () => void;
}

export interface Worker {
  readonly isBusy: () => boolean;
  /** Look for a job in so many milliseconds, and not when it was planned before. */
  plan(ms: number): void;
  /** Look for a job now. */
  start(): void;
}

const PAUSES_MS = [1000, 2000, 4000, 8000, 16_000] as const;
const LONGEST_PAUSE_MS = 30_000;
const TROUBLE_AFTER_MS = 30_000;
/** Between two jobs, so that quick changes become one. */
const REST_MS = 400;

interface Trouble {
  readonly since: number;
  readonly failures: number;
  readonly isReported: boolean;
}

export function createWorker({ next, onTrouble, onRelief }: WorkerOptions): Worker {
  let isBusy = false;
  let trouble: Trouble | null = null;
  let timer: ReturnType<typeof setTimeout> | undefined;

  const plan = (ms: number): void => {
    clearTimeout(timer);
    timer = setTimeout(start, ms);
  };
  const start = (): void => void run();
  const run = async (): Promise<void> => {
    const job = isBusy ? null : next();
    if (job === null) return;
    isBusy = true;
    const isDone = await job().catch(isBroken);
    isBusy = false;
    if (!isDone) plan(pauseAfterFailure());
    else if (next() !== null) plan(REST_MS);
    else endTrouble();
  };
  const pauseAfterFailure = (): number => {
    const now = performance.now();
    const { since, failures, isReported } = trouble ?? { since: now, failures: 0, isReported: false };
    const isTime = !isReported && now - since >= TROUBLE_AFTER_MS;
    if (isTime) onTrouble();
    trouble = { since, failures: failures + 1, isReported: isReported || isTime };
    return PAUSES_MS[failures] ?? LONGEST_PAUSE_MS;
  };
  const endTrouble = (): void => {
    const wasReported = trouble?.isReported === true;
    trouble = null;
    if (wasReported) onRelief();
  };
  return { isBusy: () => isBusy, plan, start };
}

/** A job reports its failures. An error is a fault of the page, but it must not end the work for good. */
function isBroken(error: unknown): false {
  console.error("drawings: a job broke off", error);
  return false;
}
