/** A WebSocket that does what the test says. Put it in with `installSockets()`. */

import { vi } from "vitest";

export class FakeSocket extends EventTarget {
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSING = 2;
  static readonly CLOSED = 3;

  readyState = FakeSocket.CONNECTING;
  readonly sent: string[] = [];

  constructor(readonly url: string) {
    super();
    sockets.push(this);
  }

  /** The page says that it is done with this one. */
  close(): void {
    if (this.readyState === FakeSocket.CONNECTING || this.readyState === FakeSocket.OPEN) {
      this.readyState = FakeSocket.CLOSING;
    }
  }

  send(text: string): void {
    if (this.readyState === FakeSocket.CONNECTING) throw new DOMException("still connecting", "InvalidStateError");
    if (this.readyState === FakeSocket.OPEN) this.sent.push(text);
  }

  // --- what the network does ---

  accept(): void {
    this.readyState = FakeSocket.OPEN;
    this.dispatchEvent(new Event("open"));
  }

  say(message: unknown): void {
    const data = typeof message === "string" ? message : JSON.stringify(message);
    this.dispatchEvent(new MessageEvent("message", { data }));
  }

  /** The connection is gone, or was never made. */
  break(): void {
    this.readyState = FakeSocket.CLOSED;
    this.dispatchEvent(new Event("error"));
    this.dispatchEvent(new Event("close"));
  }
}

let sockets: FakeSocket[] = [];

export interface SocketRow {
  readonly all: readonly FakeSocket[];
  /** The newest one. */
  readonly last: FakeSocket;
  /** Those the page has not given up. */
  readonly alive: readonly FakeSocket[];
}

export function installSockets(): SocketRow {
  sockets = [];
  vi.stubGlobal("WebSocket", FakeSocket);
  return {
    get all() {
      return sockets;
    },
    get last() {
      const last = sockets.at(-1);
      if (last === undefined) throw new Error("the page has not connected");
      return last;
    },
    get alive() {
      return sockets.filter((socket) => socket.readyState <= FakeSocket.OPEN);
    },
  };
}

/** The page is put into the background or fetched back. */
export function setVisible(isVisible: boolean): void {
  vi.spyOn(document, "visibilityState", "get").mockReturnValue(isVisible ? "visible" : "hidden");
  vi.spyOn(document, "hidden", "get").mockReturnValue(!isVisible);
  document.dispatchEvent(new Event("visibilitychange"));
}
