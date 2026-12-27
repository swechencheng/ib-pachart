/** The conversation with the server, as docs/protocol.md describes it. What the server says ends up in the state. */

import { batch } from "@preact/signals";
import type { ClientMessage, Hello, ServerMessage } from "../protocol.ts";
import { connection, hello, notify, status } from "../state.ts";
import type { ServerApi } from "./api.ts";
import { judgeBuild } from "./build_check.ts";
import { type Commands, createCommands } from "./commands.ts";
import { createDeskNews, type DeskNews } from "./desk.ts";
import { isGreeted, isMisfit, lastHeardMs } from "./line.ts";
import { readMessage } from "./messages.ts";
import { reportOnce } from "./report.ts";
import { openSocket } from "./socket.ts";
import { createTimekeeper, type Timekeeper } from "./time.ts";
import { createViewing } from "./viewing.ts";

export interface SessionOptions {
  readonly url: string;
  /** The build of this page. */
  readonly build: string;
  /** Loads the page again. */
  readonly reload: () => void;
}

export interface Session extends ServerApi {
  stop(): void;
}

export function createSession({ url, build, reload }: SessionOptions): Session {
  const say = (message: ClientMessage): boolean => socket.send(JSON.stringify(message));
  const commands = createCommands((message) => connection.peek() === "live" && say(message));
  const time = createTimekeeper(say);
  const desk = createDeskNews();
  const viewing = createViewing(say);

  const greet = (message: Hello): void => {
    const verdict = judgeBuild(message, build);
    isMisfit.value = verdict === "other version";
    if (verdict === "reload") {
      socket.close();
      reload();
    }
    if (verdict === "reload" || verdict === "other version") return;
    if (verdict === "other build") notify("warn", "This page and the server are from different builds. Load this page again.");
    time.begin(message.nowMs);
    hello.value = message;
    desk.begin(message.canTrade);
    isGreeted.value = true;
    viewing.begin();
  };

  const take = (message: ServerMessage): void => {
    switch (message.t) {
      case "hello":
        return greet(message);
      case "snap":
      case "live":
        time.heard(message.nowMs);
        return viewing.take(message);
      case "status":
        status.value = message;
        return;
      case "trade":
        return desk.take(message);
      case "ack":
        // The page has already said that there is no answer. What was done shows up in `trade`, a refusal would not.
        if (!commands.answered(message) && !message.ok) notify("warn", message.text);
        return;
      case "note":
        return notify(message.level, message.text);
      case "pong":
        return time.answered(message);
    }
  };

  const lose = (): void => {
    time.end();
    isGreeted.value = false;
    viewing.end();
    commands.abandon();
  };

  const hear = (text: string): void => {
    try {
      take(readMessage(text, time.nowMs()));
    } catch (error: unknown) {
      reportOnce("a message of the server is ignored", error);
    }
    if (connection.peek() === "live") lastHeardMs.value = time.nowMs();
  };

  const socket = openSocket(url, {
    received: (text) => inOneStep(() => hear(text)),
    lost: () => inOneStep(lose),
  });

  return {
    watch: viewing.watch,
    ...ordersOf(commands, desk, time),
    nowMs: time.nowMs,
    stop() {
      socket.close();
      lose();
      viewing.stop();
    },
  };
}

/**
 * The page sees a change of the state as a whole, and only when the work here is done: a part of it that breaks on
 * the change can neither damage the conversation nor pass for a damaged message.
 */
function inOneStep(change: () => void): void {
  try {
    batch(change);
  } catch (error: unknown) {
    reportOnce("a part of the page cannot follow", error);
  }
}

/** What the trader can ask for. Each request gets its own id and the moment of the press, and is sent once. */
function ordersOf(commands: Commands, desk: DeskNews, time: Timekeeper): Omit<ServerApi, "watch" | "nowMs"> {
  return {
    command(cmd) {
      const account = desk.account();
      return commands.send((id) => (account === null ? null : { t: "cmd", id, account, atMs: time.nowMs(), cmd }));
    },
    switchAccount: (to, isConfirmed) =>
      desk.asked(to, commands.send((id) => ({ t: "account", id, atMs: time.nowMs(), to, isConfirmed }))),
    rollNow: (symbol) => commands.send((id) => ({ t: "roll", id, atMs: time.nowMs(), symbol })),
  };
}
