/** The way to the server for every part of the page. `main.ts` connects it; tests put in their own. */

import type { AccountKind, Ack, Command } from "../protocol.ts";

export interface ServerApi {
  /** Show another symbol; the snapshot arrives through the state. */
  watch(symbol: string): void;
  /**
   * Send a command of the trader for the account on the screen. Never sent twice. Resolves with the server's
   * answer; when there is none, because the connection broke, with `ok: false` and the code "unknown_outcome".
   */
  command(command: Command): Promise<Ack>;
  switchAccount(to: AccountKind, isConfirmed: boolean): Promise<Ack>;
  rollNow(symbol: string): Promise<Ack>;
  /** The server's clock in milliseconds. */
  nowMs(): number;
}

let current: ServerApi | null = null;

export function server(): ServerApi {
  if (current === null) throw new Error("the server connection has not been set up");
  return current;
}

export function connectServer(api: ServerApi): void {
  current = api;
}
