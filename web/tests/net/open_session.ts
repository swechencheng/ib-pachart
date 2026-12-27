/** A page with a real session and a network that the test plays. For happy-dom with fake timers. */

import { type Mock, vi } from "vitest";
import { live } from "../../src/data/live.ts";
import { SessionIndex } from "../../src/data/sessions.ts";
import * as line from "../../src/net/line.ts";
import { type Session, createSession } from "../../src/net/session.ts";
import type { ClientMessage, ServerMessage } from "../../src/protocol.ts";
import { chosenRule, watchedSymbol } from "../../src/settings.ts";
import * as state from "../../src/state.ts";
import { installSockets, type SocketRow } from "./fake_socket.ts";
import * as says from "./server_says.ts";

export interface OpenSession {
  readonly session: Session;
  readonly sockets: SocketRow;
  readonly reload: Mock<() => void>;
  /** The true time, as the server knows it. */
  nowMs(): number;
  /** The server says something on the newest connection. */
  say(...messages: readonly ServerMessage[]): void;
  /** The network connects and the server greets, then shows MES and an empty desk. */
  greet(): void;
  /** What the page has said on the newest connection, of one kind. */
  heard<K extends ClientMessage["t"]>(kind: K): readonly Extract<ClientMessage, { t: K }>[];
}

/** So much the clock of the device is wrong. */
const DEVICE_ERROR_MS = 3 * 3_600_000;

export function openSession(build = "test"): OpenSession {
  const nowMs = (): number => Date.now() + DEVICE_ERROR_MS;
  vi.setSystemTime(says.NOW_MS - DEVICE_ERROR_MS);
  clearPage();
  const sockets = installSockets();
  const reload = vi.fn<() => void>();
  const session = createSession({ url: "ws://chart/ws", build, reload });
  const say = (...messages: readonly ServerMessage[]): void => {
    for (const message of messages) sockets.last.say(message);
  };
  return {
    session,
    sockets,
    reload,
    nowMs,
    say,
    greet() {
      sockets.last.accept();
      say(says.hello({ nowMs: nowMs() }), says.status(), says.snap(1, { nowMs: nowMs() }), says.trade());
    },
    heard(kind) {
      const all = sockets.last.sent.map((text) => JSON.parse(text) as ClientMessage);
      return all.filter((message): message is Extract<ClientMessage, { t: typeof kind }> => message.t === kind);
    },
  };
}

function clearPage(): void {
  sessionStorage.clear();
  watchedSymbol.value = null;
  chosenRule.value = null;
  state.connection.value = "opening";
  for (const known of [state.hello, state.status, state.trade, state.market, state.lastPrice, state.bid, state.ask, state.pad]) {
    known.value = null;
  }
  state.toasts.value = [];
  state.draftPrice.value = null;
  state.draftPair.value = null;
  line.isGreeted.value = false;
  line.isMisfit.value = false;
  line.lastHeardMs.value = null;
  line.lastPriceMs.value = null;
  live.sessions.value = SessionIndex.empty;
  live.store.reset([], false);
}
