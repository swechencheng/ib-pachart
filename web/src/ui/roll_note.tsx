import type { JSX } from "preact";
import type { RollInfo } from "../protocol.ts";
import { canTrade, market, trade } from "../state.ts";
import { rollNow } from "../trade/actions.ts";

interface Props {
  readonly onPick?: () => void;
}

const day = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });

/** The next contract: from when on, or, when something holds the change back, a key that makes it. */
export function RollNote({ onPick }: Props): JSX.Element | null {
  const roll = market.value?.roll ?? null;
  if (roll === null) return null;
  if (roll.state === "planned") {
    return (
      <span class="note" title={`The charts and new orders change to ${roll.next} by themselves`}>
        {roll.next} from {day.format(Date.parse(roll.date))}
      </span>
    );
  }
  return canTrade.value ? <RollKey {...roll} onPick={onPick} /> : <span class="note">The roll to {roll.next} waits</span>;
}

function RollKey({ next, onPick }: RollInfo & Props): JSX.Element | null {
  if (market.value === null) return null;
  const { symbol, contract } = market.value;
  const alert = trade.value?.alerts.find((item) => item.kind === "roll" && item.subject === symbol);
  const reason = `The roll waits for the position or the orders in ${contract.name}. It works as soon as they are gone.`;
  const pick = (): void => {
    void rollNow(symbol);
    onPick?.();
  };
  return (
    <button type="button" class="note-key" title={alert?.text ?? reason} onClick={pick}>
      Roll to {next} now
    </button>
  );
}
