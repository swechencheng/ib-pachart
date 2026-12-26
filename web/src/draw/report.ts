/**
 * Errors inside a paint or an event of the drawing library. They must not get out, because the library would then
 * keep the chart locked. Each one is written down once, not once per frame.
 */

export type Report = (what: string, error: unknown) => void;

export function createReport(): Report {
  const known = new Set<string>();
  return (what, error) => {
    if (known.has(what)) return;
    known.add(what);
    console.error(`drawings: ${what} failed`, error);
  };
}
