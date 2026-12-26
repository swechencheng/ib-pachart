/** Whether this page and the server belong together. After an update of the server an open page is an old one. */

import { type Hello, PROTOCOL_VERSION } from "../protocol.ts";

/** `reload`: load the page again. The other two mean that this has not helped: only another version is a reason to stop. */
export type Verdict = "fits" | "reload" | "other build" | "other version";

/** The build id of pages from the development server. They are always newer than any build. */
const DEVELOPMENT = "dev";
const MEMORY = "pachart.reloadedFor";

export function judgeBuild(
  server: Pick<Hello, "version" | "build">,
  ownBuild: string,
  storage: Pick<Storage, "getItem" | "setItem" | "removeItem"> = sessionStorage,
): Verdict {
  const isSameVersion = server.version === PROTOCOL_VERSION;
  if (isSameVersion && (server.build === ownBuild || ownBuild === DEVELOPMENT)) {
    storage.removeItem(MEMORY);
    return "fits";
  }
  if (isFirstTry(storage, `${server.version}/${server.build}`)) return "reload";
  return isSameVersion ? "other build" : "other version";
}

/** What cannot be remembered must not be tried: the page would load itself for ever. */
function isFirstTry(storage: Pick<Storage, "getItem" | "setItem">, server: string): boolean {
  try {
    if (storage.getItem(MEMORY) === server) return false;
    storage.setItem(MEMORY, server);
    return storage.getItem(MEMORY) === server;
  } catch {
    return false;
  }
}
