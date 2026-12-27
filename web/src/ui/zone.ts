/**
 * All times of day on the page are in the time zone in which it was loaded, and the charts keep what they have written. On
 * a journey only the bars to come would get the new zone, beside the old ones: 15:35 and then 10:30.
 */

const LOOK_MS = 10_000;

const zoneNow = (): string => Intl.DateTimeFormat().resolvedOptions().timeZone;

/** Calls `reload` when the computer has moved to another time zone. Returns the function that ends it. */
export function followZone(reload: () => void): () => void {
  const zone = zoneNow();
  const look = (): void => {
    if (zoneNow() !== zone) reload();
  };
  const timer = setInterval(look, LOOK_MS);
  document.addEventListener("visibilitychange", look);
  return () => {
    clearInterval(timer);
    document.removeEventListener("visibilitychange", look);
  };
}
