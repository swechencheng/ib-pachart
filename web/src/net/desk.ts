/** What the server has said about the desk of the trader on the present connection. */

import type { AccountKind, Ack, Trade } from "../protocol.ts";
import { notify, question, trade } from "../state.ts";
import { lostEntries } from "./lost_entries.ts";

export interface DeskNews {
  /** The server has greeted the page on a new connection. What the page knows of the desk is old until the first news. */
  begin(mayTrade: boolean): void;
  take(message: Trade): void;
  /** The page has asked for this account. Until there is an answer, the change to it is no news. */
  asked(to: AccountKind, answer: Promise<Ack>): Promise<Ack>;
  /** The active account, null as long as this connection has not told it: then no command can be meant for it. */
  account(): AccountKind | null;
}

export function createDeskNews(): DeskNews {
  let newest: Trade | null = null;
  let wanted: AccountKind | null = null;

  return {
    begin(mayTrade) {
      newest = null;
      if (!mayTrade) trade.value = null;
    },
    take(message) {
      const before = trade.peek();
      if (before !== null && before.account !== message.account) tellAccount(message.account, message.account === wanted);
      if (before !== null && newest === null) tellLostEntries(before, message);
      newest = message;
      trade.value = message;
    },
    async asked(to, answer) {
      wanted = to;
      const ack = await answer;
      wanted = null;
      return ack;
    },
    account: () => newest?.account ?? null,
  };
}

/**
 * A restart leads back to paper, another page can change the account, and so can a request of this page that was held up
 * on its way. From now on every order goes to the new one. A question that is open is about the old one: its yes would
 * reach the new one, with the numbers of the old orders.
 */
function tellAccount(account: AccountKind, isWanted: boolean): void {
  const open = question.peek();
  open?.answer(false);
  if (isWanted && open === null) return;
  notify("warn", `The server is on the ${account} account now.${open === null ? "" : " Nothing was sent."}`);
}

/** A restarted server has forgotten the armed entries. */
function tellLostEntries(before: Trade, now: Trade): void {
  const lost = lostEntries(before, now);
  if (lost === 0) return;
  const [what, them] = lost === 1 ? ["The armed entry is", "it"] : [`${lost} armed entries are`, "them"];
  notify("warn", `${what} gone, probably because the server was restarted. Arm ${them} again if you still want ${them}.`);
}
