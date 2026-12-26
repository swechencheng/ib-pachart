export interface Paced {
  (): void;
  /** Drops the call that is still to come. */
  cancel(): void;
}

/** Runs `action` at once, but not again before the pause is over; calls during the pause are made up for by one at its end. */
export function paced(pauseMs: number, action: () => void): Paced {
  let timer: ReturnType<typeof setTimeout> | undefined;
  let isDue = false;

  const run = (): void => {
    isDue = false;
    timer = setTimeout(() => {
      timer = undefined;
      if (isDue) run();
    }, pauseMs);
    action();
  };
  const call = (): void => {
    if (timer === undefined) run();
    else isDue = true;
  };
  const cancel = (): void => {
    clearTimeout(timer);
    timer = undefined;
    isDue = false;
  };
  return Object.assign(call, { cancel });
}
