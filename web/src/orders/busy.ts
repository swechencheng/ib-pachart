/** Commands that are on their way: whatever has sent one waits for the answer before it can send the next. */

import { signal } from "@preact/signals";

export interface Busy {
  has(id: string): boolean;
  /** Resolves with whether `command` was accepted; without sending anything when one of `ids` is waiting already. */
  run(ids: readonly string[], command: () => Promise<boolean>): Promise<boolean>;
}

export function createBusy(): Busy {
  const waiting = signal<ReadonlySet<string>>(new Set());
  return {
    has: (id) => waiting.value.has(id),
    async run(ids, command) {
      if (ids.some((id) => waiting.peek().has(id))) return false;
      waiting.value = new Set([...waiting.peek(), ...ids]);
      try {
        return await command();
      } catch (error) {
        console.error("a command from the chart failed", error);
        return false;
      } finally {
        waiting.value = new Set([...waiting.peek()].filter((id) => !ids.includes(id)));
      }
    },
  };
}
