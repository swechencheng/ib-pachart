/** The line below the chart of a phone: whose money is at stake, what is open, and the key that opens the panel. */

import type { JSX } from "preact";
import { useLayoutEffect, useMemo, useRef } from "preact/hooks";
import { isPanelOpen } from "../state.ts";
import { AccountKey } from "../ui/account.tsx";
import { isAimed } from "../ui/aim.ts";
import { barNote, isFlat } from "./bar_note.ts";
import { isOpen, opposedWords } from "./open_position.ts";
import { paintWithFrames } from "./painted.ts";
import { PositionLine } from "./position.tsx";

export function TradeBar(): JSX.Element {
  const stopFrames = useMemo(paintWithFrames, []); // the panel does the same, but it is not always there
  useLayoutEffect(() => stopFrames, []);
  return (
    <div class="trade-bar" role="group" aria-label="Account and position">
      <AccountKey />
      <Standing />
      <PanelKey />
    </div>
  );
}

/** The key beside it is there for the keyboard and for screen readers; a thumb may hit these words too. */
function Standing(): JSX.Element {
  const note = barNote.value;
  return (
    <div class="standing" onClick={showPosition}>
      <StandingPosition isAlone={note === null} />
      {note !== null && (
        <p class="standing-note" data-level={note.level ?? undefined} role={note.level === null ? undefined : "alert"}>
          {note.text}
        </p>
      )}
    </div>
  );
}

function StandingPosition({ isAlone }: { readonly isAlone: boolean }): JSX.Element | null {
  if (isOpen.value) return <PositionLine />;
  if (opposedWords.value !== "") return <b>{opposedWords}</b>;
  return isAlone && isFlat.value ? <p>No position</p> : null;
}

/** Opens the panel with the position in sight. Only what the panel scrolls is moved, nothing around it. */
function showPosition(): void {
  isPanelOpen.value = true;
  requestAnimationFrame(() => {
    const card = document.querySelector(".panel-body > .position");
    const body = card?.parentElement;
    if (card === null || body == null) return;
    body.scrollTop += card.getBoundingClientRect().top - body.getBoundingClientRect().top;
  });
}

function PanelKey(): JSX.Element {
  const isShown = isPanelOpen.value;
  /** Since when the key says this. The second of two quick taps would undo the first one. */
  const since = useRef(0);
  useLayoutEffect(() => {
    since.current = performance.now();
  }, [isShown]);
  return (
    <button
      type="button"
      class="panel-key"
      onClick={(event) => {
        if (isAimed(event, since.current)) isPanelOpen.value = !isShown;
      }}
    >
      {isShown ? "Hide" : "Trade"}
    </button>
  );
}
