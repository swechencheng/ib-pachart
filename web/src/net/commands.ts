/** Commands on their way. Each one is sent once and resolves once: with the server's answer, or saying that there is none. */

import type { Ack, ClientMessage } from "../protocol.ts";

const PATIENCE_MS = 8000;

export interface Commands {
  /** Sends the message that is made for a new id, and waits for the answer. Null: there is nobody to send it to yet. */
  send(message: (id: string) => ClientMessage | null): Promise<Ack>;
  /** False when nobody waits for this answer any more. */
  answered(ack: Ack): boolean;
  /** The connection broke: nobody will answer what is still on its way. */
  abandon(): void;
}

/** `transmit` says whether it could send. */
export function createCommands(transmit: (message: ClientMessage) => boolean): Commands {
  const page = randomText();
  const waiting = new Map<string, (ack: Ack) => void>();
  let count = 0;

  const settle = (ack: Ack): boolean => {
    const resolve = waiting.get(ack.id);
    resolve?.(ack);
    return resolve !== undefined;
  };

  return {
    send(write) {
      count += 1;
      const id = `${page}-${count}`;
      const message = write(id);
      if (message === null || !transmit(message)) {
        return Promise.resolve(refused(id, "not_connected", "Not connected. Nothing was sent."));
      }
      return new Promise((resolve) => {
        const timer = setTimeout(() => settle(withoutAnswer(id)), PATIENCE_MS);
        waiting.set(id, (ack) => {
          clearTimeout(timer);
          waiting.delete(id);
          resolve(ack);
        });
      });
    },
    answered: settle,
    abandon() {
      for (const id of waiting.keys()) settle(withoutAnswer(id));
    },
  };
}

function refused(id: string, code: string, text: string): Ack {
  return { t: "ack", id, ok: false, code, text };
}

function withoutAnswer(id: string): Ack {
  return refused(id, "unknown_outcome", "No answer from the server. Check your orders before you try again.");
}

/** `crypto.randomUUID` exists only on pages from https or this computer. */
function randomText(): string {
  return Array.from(crypto.getRandomValues(new Uint8Array(8)), (byte) => byte.toString(16).padStart(2, "0")).join("");
}
