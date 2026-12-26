/** `action`, but a failure is reported once and does not reach the caller: one part must not stop the paint of the others. */
export function guarded<Args extends readonly unknown[]>(name: string, action: (...args: Args) => void): (...args: Args) => void {
  let hasFailed = false;
  return (...args) => {
    try {
      action(...args);
    } catch (error) {
      if (!hasFailed) console.error(`chart: ${name} failed`, error);
      hasFailed = true;
    }
  };
}
