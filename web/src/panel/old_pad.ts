import { computed, effect, type ReadonlySignal, useComputed, useSignal } from "@preact/signals";
import { useLayoutEffect } from "preact/hooks";
import { BAR_SECONDS } from "../data/types.ts";
import type { ExitRule } from "../protocol.ts";
import { serverSecond } from "../ui/second.ts";
import { painted } from "./painted.ts";

/** Prices that stay the same are not sent again: after this time without news the old ones are the new ones. */
const PATIENCE_MS = 500;
/** Two seconds after its end a bar is final, and the pad goes on to the next one: later only when history has to fill a gap. */
const LATE_SECONDS = 3;

/** The part of the rule that moves the stop. The target is not on the keys. */
const stopRule = computed(() => stopRuleOf(painted.rule.value));

function stopRuleOf({ mode, ticks }: ExitRule): string {
  return mode === "ticks" ? `${mode} ${ticks}` : mode;
}

/** The bar that the pad calls the running one has been over for a while: the chart is ahead of the keys. */
const isBehind = computed(() => {
  const running = painted.pad.value?.close;
  return running != null && serverSecond.value >= running.time + BAR_SECONDS + LATE_SECONDS;
});

/** True as long as the prices on the keys are those of bars that are over, or may be those of another stop rule. */
export function useOldPad(): ReadonlySignal<boolean> {
  const isOfOldRule = useSignal(false);
  useLayoutEffect(() => {
    let known = { rule: stopRule.peek(), pad: painted.pad.peek() };
    return effect(() => {
      const now = { rule: stopRule.value, pad: painted.pad.value };
      isOfOldRule.value = now.rule !== known.rule && now.pad === known.pad;
      known = now;
      const timer = setTimeout(() => (isOfOldRule.value = false), PATIENCE_MS);
      return () => clearTimeout(timer);
    });
  }, []);
  return useComputed(() => isOfOldRule.value || isBehind.value);
}
