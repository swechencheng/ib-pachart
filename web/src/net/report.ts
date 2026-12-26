const reported = new Set<string>();

/** Writes an error to the console, but only the first time: some of them could come with every price. */
export function reportOnce(what: string, error: unknown): void {
  const text = `${what}: ${String(error)}`;
  if (reported.has(text)) return;
  reported.add(text);
  console.error(what, error);
}
