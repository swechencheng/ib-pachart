/** Lets browser tests look at the bars and the state. Only a simulation does that, never a page with real prices. */

import { effect } from "@preact/signals";
import { live } from "../data/live.ts";
import * as state from "../state.ts";

const NAME = "__pachart";

/** Follows the server from now on. Returns the function that ends it. */
export function exposeToTests(build: string = __BUILD_ID__): () => void {
  const isDevelopment = build === "dev";
  return effect(() => {
    if (!(state.hello.value?.isSimulated ?? isDevelopment)) return undefined;
    Reflect.set(window, NAME, { live, state });
    return () => void Reflect.deleteProperty(window, NAME);
  });
}
