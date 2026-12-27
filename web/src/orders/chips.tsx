/**
 * The chips beside the lines. What they say comes from the rows; where they lie is written straight onto the
 * elements by `moveChips` while the chart paints, so that a chip never lags behind its line.
 */

import { computed, type ReadonlySignal } from "@preact/signals";
import type { JSX } from "preact";
import { useRef } from "preact/hooks";
import { sentence } from "../format.ts";
import type { AccountKind } from "../protocol.ts";
import { market, trade } from "../state.ts";
import { isStillOn } from "../trade/actions.ts";
import { isRecent } from "../ui/aim.ts";
import type { Places } from "./layout.ts";
import type { ChipKey, Row } from "./rows.ts";

const activeAccount = computed(() => trade.value?.account);
const shownContract = computed(() => market.value?.contract.id);

export function Chips({ rows }: { readonly rows: ReadonlySignal<readonly Row[]> }): JSX.Element {
  return (
    <>
      {rows.value.map((row) => (
        <Chip key={row.key} row={row} />
      ))}
    </>
  );
}

function Chip({ row }: { readonly row: Row }): JSX.Element {
  const { key, kind, tone, state, strokes, name, priceText, isPriceShown, amount, hint, keys, grip } = row;
  return (
    <div
      class="order-chip"
      role="group"
      aria-label={name}
      data-row={key}
      data-kind={kind}
      data-tone={tone}
      data-state={state}
      data-dash={strokes[0]?.dash}
      data-movable={grip !== null}
      title={hint === "" ? undefined : sentence(hint)}
    >
      <b>{name}</b>
      <span class="order-chip-price" data-shown={isPriceShown}>
        {priceText}
      </span>
      {typeof amount === "string" ? <span>{amount}</span> : <Result amount={amount} />}
      {keys.map((shown, index) => (
        // By their place: the words on a key change with the market, the key stays the same.
        <Key key={index} shown={shown} />
      ))}
    </div>
  );
}

/** Follows the market, so only this one is rendered with every price. */
function Result({ amount }: { readonly amount: ReadonlySignal<string> }): JSX.Element {
  const text = amount.value;
  const look = text.startsWith("+") ? "gain" : text.startsWith("\u2212") ? "loss" : undefined;
  return <span class={look}>{text}</span>;
}

/** What a press is for. */
interface Meant {
  readonly key: ChipKey;
  readonly account: AccountKind | undefined;
}

/**
 * Does what it said when the pointer went down, even if the market has changed its words before the release. A press
 * right after such a change was meant for the words before: "Exit at stop" is a new trade once the position is closed.
 * The same words on the other account or in another symbol are another order too.
 */
function Key({ shown }: { readonly shown: ChipKey }): JSX.Element {
  const account = activeAccount.value;
  const meaning = `${account} ${shownContract.value} ${shown.text}`;
  const known = useRef({ meaning, change: -Infinity });
  if (known.current.meaning !== meaning) known.current = { meaning, change: performance.now() };
  /** What a press means that begins now; null when it does not count. */
  const meantNow = (): Meant | null => (shown.obstacle !== "" || isRecent(known.current.change) ? null : { key: shown, account });
  const pressed = useRef<Meant | null>(null);
  const press = ({ detail }: MouseEvent): void => {
    const isFromKeyboard = detail === 0;
    const meant = isFromKeyboard ? meantNow() : pressed.current;
    pressed.current = null;
    if (meant !== null && isStillOn(meant.account)) meant.key.press();
  };
  return (
    <button
      type="button"
      class="order-chip-key"
      data-look={shown.look}
      title={sentence(shown.obstacle || shown.title)}
      aria-label={shown.look === "close" ? shown.title : undefined}
      disabled={shown.obstacle !== ""}
      // The browser reports it even while the key is off, and the click if it is on by then.
      onPointerDown={() => void (pressed.current = meantNow())}
      // A space that is typed later must not press it again.
      onMouseDown={(event) => event.preventDefault()}
      onClick={press}
    >
      {shown.text}
    </button>
  );
}

export interface ChipMeasures {
  readonly height: number;
  /** Physical pixels per CSS pixel. */
  readonly ratio: number;
  /** The row under the pointer or in the hand. */
  readonly strong: string | null;
}

/** Runs inside the paint of the chart: it writes only, and only what has changed. */
export function moveChips(layer: HTMLElement, places: Places, { height, ratio, strong }: ChipMeasures): void {
  for (const chip of layer.querySelectorAll<HTMLElement>(".order-chip")) {
    const key = chip.dataset["row"] ?? "";
    const place = places.get(key);
    if (chip.hidden !== (place === undefined)) chip.hidden = place === undefined;
    if (place === undefined) continue;
    const top = `${Math.round((place.y - height / 2) * ratio) / ratio}px`;
    if (chip.style.getPropertyValue("--y") !== top) chip.style.setProperty("--y", top);
    mark(chip, "edge", place.edge);
    mark(chip, "strong", key === strong ? "true" : null);
  }
}

function mark(chip: HTMLElement, name: "edge" | "strong", value: string | null): void {
  if ((chip.dataset[name] ?? null) === value) return;
  if (value === null) delete chip.dataset[name];
  else chip.dataset[name] = value;
}
