/**
 * Keeps the screen on while the page is visible. The browser may refuse: without a secure connection it has no such
 * function, some phones want a tap first, some save their battery. Then the screen goes dark as usual.
 */
export function keepAwake(): () => void {
  if (!("wakeLock" in navigator)) return () => {};
  const ending = new AbortController();
  let lock: WakeLockSentinel | null = null;
  let isAsking = false;

  const ask = async (): Promise<void> => {
    const isHeld = lock !== null && !lock.released;
    if (isHeld || isAsking || document.visibilityState !== "visible") return;
    isAsking = true;
    try {
      lock = await navigator.wakeLock.request("screen");
      if (ending.signal.aborted) await lock.release();
    } catch {
      // Refused for now. The next tap asks again.
    } finally {
      isAsking = false;
    }
  };
  const again = (): void => void ask();
  document.addEventListener("visibilitychange", again, { signal: ending.signal });
  window.addEventListener("pointerdown", again, { signal: ending.signal });
  again();
  return () => {
    ending.abort();
    void lock?.release();
  };
}
