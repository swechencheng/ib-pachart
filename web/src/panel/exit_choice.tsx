/** Where the stop and the target of the next entry go. The keys above follow as soon as the server has answered. */

import { computed, useSignal } from "@preact/signals";
import type { JSX } from "preact";
import { useLayoutEffect, useRef } from "preact/hooks";
import type { StopMode } from "../protocol.ts";
import { market } from "../state.ts";
import { chooseRule, ruleNow, usualRule } from "../trade/rule.ts";
import { Field } from "./field.tsx";
import { distanceProblem } from "./inputs.ts";

const MAX_TICKS = 1000;
const TARGETS: readonly number[] = [1, 2, 3, 0];
const DISTANCE_HINT = "A fixed distance from the entry, also for Swing and Bar where the bars are too near";

const rule = computed(ruleNow);
/** The target of the configuration. Its key stays when another one is chosen, or the others would move. */
const usual = computed(() => usualRule(market.value?.symbol ?? "").r);
const ticks = computed(() => rule.value.ticks);

export function StopChoice(): JSX.Element {
  const chooses = (mode: StopMode): { "aria-pressed": boolean; onClick: () => void } => ({
    "aria-pressed": rule.value.mode === mode,
    onClick: () => chooseRule({ mode }),
  });
  return (
    <>
      <span>Stop</span>
      <div class="choice" role="group" aria-label="Stop">
        <button type="button" title="Behind the leg the signal bar belongs to" {...chooses("swing")}>
          Swing
        </button>
        <button type="button" title="Behind the signal bar" {...chooses("bar")}>
          Bar
        </button>
        {/* A new one for every index: a number that is being typed belongs to the old one. */}
        <DistanceKey key={market.value?.instrument.family} isChosen={rule.value.mode === "ticks"} />
      </div>
    </>
  );
}

export function TargetChoice(): JSX.Element {
  const { r } = rule.value;
  const targets = [...new Set([...TARGETS, usual.value, r])];
  return (
    <>
      <span>Target</span>
      <div class="choice" role="group" aria-label="Target">
        {targets.map((multiple) => (
          <button key={multiple} type="button" aria-pressed={multiple === r} onClick={() => chooseRule({ r: multiple })}>
            {multiple === 0 ? "None" : `${multiple}R`}
          </button>
        ))}
      </div>
    </>
  );
}

/** The first press chooses the distance, one more lets the trader change its number in the same place. */
function DistanceKey({ isChosen }: { readonly isChosen: boolean }): JSX.Element {
  const isOpen = useSignal(false);
  const wasLeftByKey = useRef(false);
  const key = useRef<HTMLButtonElement>(null);
  useLayoutEffect(() => {
    // Whoever types with the keyboard goes on from here.
    if (wasLeftByKey.current) key.current?.focus();
    wasLeftByKey.current = false;
  }, [isOpen.value]);

  if (isOpen.value) {
    return (
      <Field
        label="Distance of the stop in ticks"
        counts="at once"
        value={ticks}
        takesFocus
        write={String}
        read={readDistance}
        step={(from, by) => allowed(from + by)}
        apply={(distance) => chooseRule({ ticks: distance })}
        onWrong={(isWrong) => (distanceProblem.value = isWrong ? `Stop: a distance from 1 to ${MAX_TICKS} ticks.` : "")}
        onDone={(by) => {
          wasLeftByKey.current ||= by === "key";
          isOpen.value = false;
        }}
      />
    );
  }
  return (
    <button
      ref={key}
      type="button"
      aria-pressed={isChosen}
      title={isChosen ? "Press again to change the distance" : DISTANCE_HINT}
      onClick={() => (isChosen ? (isOpen.value = true) : chooseRule({ mode: "ticks" }))}
    >
      {ticks} ticks
    </button>
  );
}

function readDistance(text: string): number | null {
  const typed = text.trim();
  return /^\d+$/.test(typed) ? allowed(Number(typed)) : null;
}

const allowed = (distance: number): number | null => (distance >= 1 && distance <= MAX_TICKS ? distance : null);
