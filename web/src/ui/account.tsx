/** Whose money is at stake. */

import type { JSX } from "preact";
import { useLayoutEffect, useRef } from "preact/hooks";
import type { AccountKind, OtherAccount as Background } from "../protocol.ts";
import { hello, trade } from "../state.ts";
import { switchAccount } from "../trade/actions.ts";
import { isAimed } from "./aim.ts";
import { Short } from "./short.tsx";

const NAMES: Readonly<Record<AccountKind, { readonly full: string; readonly short: string }>> = {
  paper: { full: "Paper account", short: "Paper" },
  real: { full: "Real account", short: "Real" },
};

/** What there is to say of the account that is not active. */
export const backgroundWords = ({ account, text }: Background): string => `${NAMES[account].full}: ${text}`;

/** Shows the active account; pressing it changes to the other one. The real one asks first. */
export function AccountKey(): JSX.Element | null {
  const active = trade.value?.account;
  /** Since when the key stands for this account. The second press of a double click would lead back to the one just left. */
  const since = useRef(0);
  useLayoutEffect(() => {
    since.current = performance.now();
  }, [active]);
  if (trade.value === null) return null;
  const { account, other } = trade.value;
  const next = account === "real" ? "paper" : "real";
  const { full, short } = NAMES[account];
  const change = `Change to the ${NAMES[next].full.toLowerCase()}`;
  return (
    <button
      type="button"
      class="account-key"
      aria-label={full}
      title={other === null ? change : `${backgroundWords(other)}. Press to change to it`}
      data-other={other !== null}
      onClick={(event) => {
        if (isAimed(event, since.current)) void switchAccount(next);
      }}
    >
      <Short text={full} rest={short} />
    </button>
  );
}

/** The account in the background still has open trades, or something is wrong in it that nobody sees here. */
export function OtherAccount(): JSX.Element | null {
  const other = trade.value?.other ?? null;
  if (other === null) return null;
  const words = backgroundWords(other);
  return (
    <span class="note" data-weight="strong" data-level={other.isBad ? "bad" : undefined} role={other.isBad ? "alert" : undefined} title={words}>
      <Short text={words} rest={`${NAMES[other.account].short}: ${other.text}`} />
    </span>
  );
}

export function SimulationMark(): JSX.Element | null {
  if (hello.value?.isSimulated !== true) return null;
  return (
    <span class="simulation" title="Simulation: the prices and the orders are made up">
      <Short text="Simulation" rest="Sim" />
    </span>
  );
}
