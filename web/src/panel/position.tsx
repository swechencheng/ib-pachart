/** The open position: what it brings, and everything that can be done with it as a whole. */

import { computed } from "@preact/signals";
import type { JSX } from "preact";
import type { Side, Trail } from "../protocol.ts";
import { isReversing } from "../settings.ts";
import { breakEven, closePosition, enterMarket, setTrail } from "../trade/actions.ts";
import { isStale } from "../ui/stale.tsx";
import { CommandKey } from "./command_key.tsx";
import { reversalObstacle } from "./entry_obstacles.ts";
import { reversalPreview } from "./faces.ts";
import { positionObstacle } from "./obstacles.ts";
import * as open from "./open_position.ts";
import { painted, shownOnPanel } from "./painted.ts";
import type { Deed } from "./press.ts";
import { isClosing } from "./shown_contract.ts";

const TRAILS: readonly { readonly mode: Trail; readonly name: string; readonly hint: string }[] = [
  { mode: "off", name: "Stop stays", hint: "The stop stays where it is" },
  { mode: "bar", name: "Trail bars", hint: "After every bar the stop goes one tick beyond it" },
  { mode: "swing", name: "Trail swings", hint: "The stop follows the turning points of the market" },
];

const side = computed(() => Math.sign(painted.position.value?.quantity ?? 0));
const reverseHint = computed(() => `Closes the position and ${side.value > 0 ? "sells" : "buys"} ${painted.quantity.value} at the market`);

/** Another position gets keys of its own: they do not take a press that was meant for the one before. */
export function PositionCard(): JSX.Element | null {
  if (open.isOpen.value) return <Card key={open.identity.value} />;
  return open.opposedWords.value === "" ? null : <OpposedCard />;
}

/** The warning beside it has the key that closes them. */
function OpposedCard(): JSX.Element {
  return (
    <section class="position" aria-label="Position">
      <div class="position-line">
        <b>{open.opposedWords}</b>
        <span>against each other</span>
      </div>
    </section>
  );
}

/** Its keys are always there and in the same places. */
function Card(): JSX.Element {
  return (
    <section class="position" aria-label="Position">
      <PositionLine />
      <div class="position-exits">
        <span data-missing={open.isStopMissing}>{open.stopWords}</span>
        <span>{open.targetWords}</span>
      </div>
      <Keys />
      <div class="choice" role="group" aria-label="Trailing">
        {TRAILS.map((choice) => (
          <TrailKey key={choice.mode} {...choice} />
        ))}
      </div>
      <OppositeEntry />
      {open.accountWords.value !== "" && (
        <p class="position-account" title="Other programs or orders by hand have traded this contract too">
          {open.accountWords}
        </p>
      )}
    </section>
  );
}

/** Only for a position that is open. */
export function PositionLine(): JSX.Element {
  return (
    <div class="position-line">
      <b>{open.title}</b>
      <span class={open.resultClass} data-old={isStale.value}>
        {open.resultWords}
      </span>
    </div>
  );
}

function Keys(): JSX.Element {
  return (
    <div class="position-keys">
      <CommandKey isMain obstacle={positionObstacle.value} read={() => toClose(null)}>
        {isClosing.value ? "Closing" : "Close"}
      </CommandKey>
      <CommandKey obstacle={open.halfObstacle.value} hint={open.halfHint.value} read={() => toClose(open.half.peek())}>
        Close half
      </CommandKey>
      <CommandKey obstacle={open.breakEvenObstacle.value} hint={open.breakEvenHint.value} read={toBreakEven}>
        Break even
      </CommandKey>
      <CommandKey
        obstacle={reversalObstacle.value}
        hint={reverseHint.value}
        meaning={reverseHint.value}
        preview={reversalPreview}
        read={toReverse}
      >
        Reverse
      </CommandKey>
    </div>
  );
}

function TrailKey({ mode, name, hint }: { readonly mode: Trail; readonly name: string; readonly hint: string }): JSX.Element {
  const isChosen = open.trail.value === mode;
  return (
    <CommandKey class="" obstacle={positionObstacle.value} hint={hint} isChosen={isChosen} read={() => (isChosen ? null : toTrail(mode))}>
      {name}
    </CommandKey>
  );
}

/** What the order keys against the position do. */
function OppositeEntry(): JSX.Element {
  return (
    <div class="position-opposite">
      <span>An opposite entry</span>
      <div class="choice" role="group" aria-label="An opposite entry">
        <OppositeKey name="Exits" reverses={false} hint="It closes the position" />
        <OppositeKey name="Reverses" reverses hint="It closes the position and opens the opposite one" />
      </div>
    </div>
  );
}

function OppositeKey({ name, reverses, hint }: { readonly name: string; readonly reverses: boolean; readonly hint: string }): JSX.Element {
  const choose = async (): Promise<void> => void (isReversing.value = reverses);
  return (
    <CommandKey class="" obstacle="" hint={hint} isChosen={isReversing.value === reverses} read={() => choose}>
      {name}
    </CommandKey>
  );
}

function toClose(quantity: number | null): Deed {
  const shown = shownOnPanel();
  return () => closePosition(quantity, shown);
}

function toBreakEven(): Deed {
  const shown = shownOnPanel();
  return () => breakEven(shown);
}

function toTrail(mode: Trail): Deed {
  const shown = shownOnPanel();
  return () => setTrail(mode, shown);
}

function toReverse(): Deed {
  const shown = { ...shownOnPanel(), isReversing: true };
  const away: Side = side.peek() > 0 ? -1 : 1;
  return () => enterMarket(away, shown);
}
