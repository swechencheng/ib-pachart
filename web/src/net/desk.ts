/** What the server has said about the desk of the trader on the present connection. */

import type { AccountKind, Trade } from "../protocol.ts";
import { notify, question, trade } from "../state.ts";
import { lostEntries } from "./lost_entries.ts";

export interface DeskNews {
  /** The server has greeted the page on a new connection. What the page knows of the desk is old until the first news. */
  begin(mayTrade: boolean): void;
  take(message: Trade): void;
  /** The active account, null as long as this connection has not told it: then no command can be meant for it. */
  account(): AccountKind | null;
}

export function createDeskNews(): DeskNews {
  let newest: Trade | null = null;

  return {
    begin(mayTrade) {
      newest = null;
      if (!mayTrade) trade.value = null;
    },
    take(message) {
      const before = trade.peek();
      if (newest === null && before !== null) tellWhatIsGone(before, message);
      if (before !== null && before.account !== message.account) dropQuestion();
      newest = message;
      trade.value = message;
    },
    account: () => newest?.account ?? null,
  };
}

/** An open question is about the other account. Its yes would reach the new one, with the numbers of the old orders. */
function dropQuestion(): void {
  const asked = question.peek();
  if (asked === null) return;
  asked.answer(false);
  notify("warn", "The account has changed. Nothing was sent.");
}

/** After a restart the server is on the paper account and has forgotten armed entries. */
function tellWhatIsGone(before: Trade, now: Trade): void {
  if (before.account !== now.account) notify("warn", `The server is on the ${now.account} account now.`);
  const lost = lostEntries(before, now);
  if (lost === 0) return;
  const [what, them] = lost === 1 ? ["The armed entry is", "it"] : [`${lost} armed entries are`, "them"];
  notify("warn", `${what} gone, probably because the server was restarted. Arm ${them} again if you still want ${them}.`);
}
