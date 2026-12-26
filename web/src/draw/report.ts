/**
 * Errors inside a paint or an event of the drawing library. They must not get out, because the library would then
 * stay in the middle of a gesture and keep the chart locked. Each is written down once, not once per frame.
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

/** `action`, but its errors go to the report. */
export function guarded<Args extends readonly unknown[]>(
  report: Report,
  what: string,
  action: (...args: Args) => void,
): (...args: Args) => void {
  return (...args) => {
    try {
      action(...args);
    } catch (error) {
      report(what, error);
    }
  };
}
