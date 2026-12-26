/** The server's time in whole epoch seconds. Its timer runs only while somebody reads the signal and the page is visible. */

import { effect, signal, untracked } from "@preact/signals";
import { server } from "../net/api.ts";
import { hello } from "../state.ts";

const SECOND_MS = 1000;

/** Changes in the moment the server's second does. */
export const serverSecond = signal(0, { watched: wake, unwatched: rest });

let timer: ReturnType<typeof setTimeout> | undefined;
let stopFollowing = (): void => {};

function wake(): void {
  document.addEventListener("visibilitychange", restart);
  // Until the server greets the page only the clock of the device is known, and that one may be wrong.
  stopFollowing = effect(() => {
    void hello.value;
    untracked(restart);
  });
}

function rest(): void {
  document.removeEventListener("visibilitychange", restart);
  stopFollowing();
  clearTimeout(timer);
}

function restart(): void {
  clearTimeout(timer);
  if (!document.hidden) tick();
}

function tick(): void {
  const nowMs = server().nowMs();
  serverSecond.value = Math.floor(nowMs / SECOND_MS);
  timer = setTimeout(tick, Math.ceil(SECOND_MS - (nowMs % SECOND_MS)));
}
