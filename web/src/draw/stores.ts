/** The stores of the families the trader has looked at. They live as long as the page. */

import { createStore, type Store, type StoreOptions } from "./store.ts";

let stores: ReadonlyMap<string, Store> = new Map();

/** The same store for the same family, so that undo and unsaved changes survive a switch to another index. */
export function storeFor(options: StoreOptions): Store {
  const known = stores.get(options.family);
  if (known !== undefined) return known;
  if (stores.size === 0) watchPage();
  const store = createStore(options);
  stores = new Map([...stores, [options.family, store]]);
  return store;
}

/** A page in the background may be ended by the system without another word. */
function watchPage(): void {
  const leave = (): void => {
    for (const store of stores.values()) store.leave();
  };
  addEventListener("pagehide", leave);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) leave();
  });
}
