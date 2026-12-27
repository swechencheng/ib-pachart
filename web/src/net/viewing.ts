/**
 * What this page looks at. It tells the server the symbol and the exit rule, and takes only messages that continue
 * without a gap from the snapshot of the wanted symbol.
 */

import { batch, effect, untracked } from "@preact/signals";
import type { ExitRule, Live, Snap, Watch } from "../protocol.ts";
import { watchedSymbol } from "../settings.ts";
import { connection } from "../state.ts";
import { ruleOf } from "../trade/rule.ts";
import { wantedSymbol } from "./line.ts";
import { paced } from "./paced.ts";
import { showChanges, showSnapshot } from "./show.ts";

const RULE_PAUSE_MS = 150;
const AGAIN_PAUSE_MS = 1000;
/** So long old data may stand on the screen without being marked, while a snapshot is on its way. */
const PATIENCE_MS = 1000;

export interface Viewing {
  /** The server has greeted the page on a new connection. */
  begin(): void;
  /** The connection is gone. */
  end(): void;
  watch(symbol: string): void;
  take(message: Snap | Live): void;
  stop(): void;
}

export function createViewing(send: (message: Watch) => void): Viewing {
  /** What the server on this connection knows; null without a connection. */
  let told: Watch | null = null;
  let seq = 0;
  /** The snapshot of the wanted symbol is there and nothing has been missed since. */
  let isComplete = false;
  let patience: ReturnType<typeof setTimeout> | undefined;

  const tell = (isFresh: boolean): void => {
    const symbol = wantedSymbol.peek();
    if (symbol === null) return;
    told = { t: "watch", symbol, rule: ruleOf(symbol), fresh: isFresh };
    send(told);
  };
  const awaitSnapshot = (): void => {
    isComplete = false;
    patience ??= setTimeout(markOld, PATIENCE_MS);
  };
  const stopWaiting = (): void => {
    clearTimeout(patience);
    patience = undefined;
  };
  const askAgain = paced(AGAIN_PAUSE_MS, () => {
    if (told !== null) tell(true);
  });
  const renew = (): void => {
    awaitSnapshot();
    askAgain();
  };
  const takeSnapshot = (message: Snap): void => {
    if (message.symbol !== wantedSymbol.peek()) return;
    try {
      showSnapshot(message);
    } catch (error: unknown) {
      renew(); // the messages to come continue from this snapshot, not from what is on the screen
      throw error;
    }
    isComplete = true;
    stopWaiting();
  };
  const isNews = (rule: ExitRule): boolean => told !== null && !isSameRule(told.rule, rule);
  const tellRule = paced(RULE_PAUSE_MS, () => {
    if (isNews(wantedRule())) tell(false);
  });
  const stopRule = effect(() => {
    if (isNews(wantedRule())) untracked(tellRule);
  });

  const end = (): void => {
    told = null;
    isComplete = false;
    stopWaiting();
    tellRule.cancel();
    askAgain.cancel();
    markOld();
  };

  return {
    begin() {
      awaitSnapshot();
      tell(true);
    },
    end,
    watch(symbol) {
      if (symbol === wantedSymbol.peek()) return;
      // At once: another index has another rule, and the server shall not hear of it twice.
      batch(() => {
        watchedSymbol.value = symbol;
        if (told === null) return;
        awaitSnapshot();
        tell(false);
      });
    },
    take(message) {
      const isNext = message.seq === seq + 1;
      seq = message.seq;
      if (message.t === "snap") takeSnapshot(message);
      else if (isComplete && !isNext) renew();
      else if (isComplete && message.symbol === wantedSymbol.peek()) showChanges(message);
    },
    stop() {
      stopRule();
      end();
    },
  };
}

/** The rule of the symbol the trader wants to see, which the charts may not show yet. */
function wantedRule(): ExitRule {
  return ruleOf(wantedSymbol.value ?? "");
}

function markOld(): void {
  if (connection.peek() === "live") connection.value = "lost";
}

function isSameRule(a: ExitRule, b: ExitRule): boolean {
  return a.mode === b.mode && a.ticks === b.ticks && a.r === b.r;
}
