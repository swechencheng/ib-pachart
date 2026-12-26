/**
 * The server's time, as well as this page can know it. The clock of the device may be wrong and may be set at any
 * moment, so only its steady timer is used; pings tell how far the server's clock is ahead of that timer.
 */

/** So many pings are remembered. The line changes, and the two clocks drift apart by a few milliseconds a minute. */
const KEPT_PINGS = 10;
/** Timers are rounded. */
const TOLERANCE_MS = 5;
/** A greeting that is further off than any line is slow means that one of the clocks was set or stood still. */
const GREETING_TOLERANCE_MS = 2000;
/** A message can be late, but not from the future. */
const FUTURE_TOLERANCE_MS = 500;
/** A correction backwards up to this size is hidden: the time stands still until it is right. */
const HIDDEN_CORRECTION_MS = 1000;

export interface ServerClock {
  /** Epoch milliseconds on the server. Small corrections never turn it back. */
  nowMs(): number;
  /** The first message of a connection tells the time; it counts until a ping is answered. */
  greeted(serverMs: number): void;
  /** The ping that left when the timer showed `sentAt` was answered at `serverMs`. */
  measured(sentAt: number, serverMs: number): void;
  /** Any other message with a time. True when it proves this clock wrong: it follows, and a ping should make it exact. */
  heard(serverMs: number): boolean;
}

interface Sample {
  readonly offset: number;
  readonly roundTrip: number;
}

/** `timer` counts milliseconds and is never set, but stands still on some devices while they sleep. */
export function createClock(timer: () => number = () => performance.now()): ServerClock {
  let samples: readonly Sample[] = [];
  let offset = Date.now() - timer();
  let shown = Number.NEGATIVE_INFINITY;

  const follow = (serverMs: number): void => {
    samples = [];
    offset = serverMs - timer();
  };

  return {
    nowMs() {
      const now = timer() + offset;
      const isHidden = now < shown && shown - now <= HIDDEN_CORRECTION_MS;
      if (!isHidden) shown = now;
      return shown;
    },
    greeted(serverMs) {
      const isClose = Math.abs(serverMs - (timer() + offset)) <= GREETING_TOLERANCE_MS;
      if (samples.length === 0 || !isClose) follow(serverMs);
    },
    measured(sentAt, serverMs) {
      const receivedAt = timer();
      const sample = { offset: serverMs - (sentAt + receivedAt) / 2, roundTrip: receivedAt - sentAt };
      const isFitting = samples.every((other) => fits(sample, other));
      samples = [...(isFitting ? samples : []), sample].slice(-KEPT_PINGS);
      offset = samples.reduce((best, other) => (other.roundTrip < best.roundTrip ? other : best)).offset;
    },
    heard(serverMs) {
      if (serverMs - (timer() + offset) <= FUTURE_TOLERANCE_MS) return false;
      follow(serverMs);
      return true;
    },
  };
}

/** A sample is wrong by at most half its round trip. Two that differ by more were not taken with the same clocks. */
function fits(a: Sample, b: Sample): boolean {
  return Math.abs(a.offset - b.offset) <= (a.roundTrip + b.roundTrip) / 2 + TOLERANCE_MS;
}
