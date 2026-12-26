/** Keeps the page's idea of the server's time right: asks for it at once on every connection and then regularly. */

import type { Ping, Pong } from "../protocol.ts";
import { createClock } from "./clock.ts";

const PING_MS = 5000;

export interface Timekeeper {
  /** Epoch milliseconds on the server. */
  nowMs(): number;
  /** The server has greeted the page on a new connection and named its time. */
  begin(serverMs: number): void;
  answered(pong: Pong): void;
  /** Any other message with a time. */
  heard(serverMs: number): void;
  end(): void;
}

export function createTimekeeper(send: (ping: Ping) => void): Timekeeper {
  const clock = createClock();
  let pinging: ReturnType<typeof setInterval> | undefined;

  const ping = (): void => send({ t: "ping", echoMs: performance.now() });
  const end = (): void => clearInterval(pinging);

  return {
    nowMs: clock.nowMs,
    begin(serverMs) {
      end();
      clock.greeted(serverMs);
      ping();
      pinging = setInterval(ping, PING_MS);
    },
    answered: (pong) => clock.measured(pong.echoMs, pong.nowMs),
    heard(serverMs) {
      if (clock.heard(serverMs)) ping();
    },
    end,
  };
}
