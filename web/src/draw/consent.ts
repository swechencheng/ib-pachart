/** A document on the server that this page cannot read is replaced only when the trader wants it. */

import { askTrader, notify } from "../state.ts";

export interface Consent {
  /** There is such a document. Tells the trader. */
  demand(): void;
  /** The trader was not asked yet, or he said no. */
  readonly isMissing: () => boolean;
  /** Nothing of this family is saved any more, because he said no. */
  readonly isRefused: () => boolean;
  /** Asks him, but not a second time after a no. */
  obtain(): Promise<boolean>;
}

export function createConsent(family: string): Consent {
  let state: "free" | "due" | "refused" = "free";
  return {
    demand() {
      state = "due";
      notify("warn", `The saved drawings of ${family} cannot be read by this page. They are left as they are.`);
    },
    isMissing: () => state !== "free",
    isRefused: () => state === "refused",
    async obtain() {
      if (state === "refused") return false;
      const isWanted = await askTrader({
        title: "Replace the saved drawings?",
        text: `This page cannot read the drawings of ${family} on the server. Saving your new ones deletes them.`,
        yes: "Replace them",
        isHeld: false,
      });
      state = isWanted ? "free" : "refused";
      if (!isWanted) notify("info", `New drawings of ${family} stay on this page and are not saved.`);
      return isWanted;
    },
  };
}
