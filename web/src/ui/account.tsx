/** Whose money is at stake. */

import type { JSX } from "preact";
import type { AccountKind } from "../protocol.ts";
import { hello, trade } from "../state.ts";
import { switchAccount } from "../trade/actions.ts";
import { Short } from "./short.tsx";

const NAMES: Readonly<Record<AccountKind, { readonly full: string; readonly short: string }>> = {
  paper: { full: "Paper account", short: "Paper" },
  real: { full: "Real account", short: "Real" },
};

/** Shows the active account; pressing it changes to the other one. The real one asks first. */
export function AccountKey(): JSX.Element | null {
  const active = trade.value?.account;
  if (active === undefined) return null;
  const other = active === "real" ? "paper" : "real";
  const { full, short } = NAMES[active];
  const change = `Change to the ${NAMES[other].full.toLowerCase()}`;
  return (
    <button type="button" class="account-key" aria-label={full} title={change} onClick={() => void switchAccount(other)}>
      <Short text={full} rest={short} />
    </button>
  );
}

/** The account in the background still has open trades. */
export function OtherAccount(): JSX.Element | null {
  const other = trade.value?.other ?? null;
  if (other === null) return null;
  const text = `${NAMES[other.account].full}: ${other.text}`;
  return (
    <span class="note" data-weight="strong" title={text}>
      {text}
    </span>
  );
}

export function SimulationMark(): JSX.Element | null {
  if (hello.value?.isSimulated !== true) return null;
  return (
    <span class="simulation" title="The prices and the orders are made up">
      Simulation
    </span>
  );
}
