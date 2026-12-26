import { computed, effect, type ReadonlySignal, useSignal } from "@preact/signals";
import { useLayoutEffect } from "preact/hooks";
import type { ExitRule } from "../protocol.ts";
import { painted } from "./painted.ts";

/** Prices that stay the same are not sent again: after this time without news the old ones are the new ones. */
const PATIENCE_MS = 500;

/** The part of the rule that moves the stop. The target is not on the keys. */
const stopRule = computed(() => stopRuleOf(painted.rule.value));

function stopRuleOf({ mode, ticks }: ExitRule): string {
  return mode === "ticks" ? `${mode} ${ticks}` : mode;
}

/** True after a change of the stop rule, as long as the prices on the keys may still be those of the old one. */
export function useOldPad(): ReadonlySignal<boolean> {
  const isOld = useSignal(false);
  useLayoutEffect(() => {
    let known = { rule: stopRule.peek(), pad: painted.pad.peek() };
    return effect(() => {
      const now = { rule: stopRule.value, pad: painted.pad.value };
      isOld.value = now.rule !== known.rule && now.pad === known.pad;
      known = now;
      const timer = setTimeout(() => (isOld.value = false), PATIENCE_MS);
      return () => clearTimeout(timer);
    });
  }, []);
  return isOld;
}
