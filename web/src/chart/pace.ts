/** When a change of the bars gets into the chart. */

export interface Pace {
  /** Something has changed. */
  ask(): void;
  /** To be called in every paint of the chart. */
  painted(): void;
  cancel(): void;
}

/**
 * Calls `run` once in the next frame, just before the library paints. The callbacks of a frame run in the order in
 * which they were asked for: ours is asked for first, then `wake` lets the library ask for its paint. The library
 * can plan the paint after the next only when it has finished this one, therefore `painted`. Without it a movement
 * would be painted in every other frame.
 */
export function everyFrame(run: (now: number) => void, wake: () => void): Pace {
  let frame = 0;
  return {
    ask() {
      if (frame === 0) {
        frame = requestAnimationFrame((now) => {
          frame = 0;
          run(now);
        });
      }
      wake();
    },
    painted() {
      if (frame !== 0) wake();
    },
    cancel() {
      cancelAnimationFrame(frame);
      frame = 0;
    },
  };
}

/** Calls `run` at once, but not more often than every `ms`; what comes in between is done at the end of that time. */
export function atMostEvery(ms: number, run: (now: number) => void): Pace {
  let timer: ReturnType<typeof setTimeout> | undefined;
  let ranAt = Number.NEGATIVE_INFINITY;
  const call = (): void => {
    timer = undefined;
    ranAt = performance.now();
    run(ranAt);
  };
  return {
    ask() {
      if (timer !== undefined) return;
      const rest = ranAt + ms - performance.now();
      if (rest <= 0) call();
      else timer = setTimeout(call, rest);
    },
    painted() {},
    cancel() {
      clearTimeout(timer);
      timer = undefined;
    },
  };
}
