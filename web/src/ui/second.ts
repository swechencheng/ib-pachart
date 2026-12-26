/** The server's time in whole epoch seconds. Its timer runs only while somebody reads the signal and the page is visible. */

import { signal } from "@preact/signals";
import { server } from "../net/api.ts";

const SECOND_MS = 1000;

/** Changes in the moment the server's second does. */
export const serverSecond = signal(0, { watched: wake, unwatched: rest });

let timer: ReturnType<typeof setTimeout> | undefined;

function wake(): void {
  document.addEventListener("visibilitychange", restart);
  restart();
}

function rest(): void {
  document.removeEventListener("visibilitychange", restart);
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
