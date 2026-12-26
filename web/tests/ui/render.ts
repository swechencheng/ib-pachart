/** Puts a component on the page of happy-dom, as a browser would show it. */

import { type ComponentChild, render } from "preact";
import { act } from "preact/test-utils";

export interface Shown {
  readonly root: HTMLElement;
  /** The first element that fits; fails the test when there is none. */
  get<E extends Element = HTMLElement>(selector: string): E;
  all(selector: string): readonly HTMLElement[];
  /** What can be read at the first element that fits. */
  text(selector: string): string;
  remove(): void;
}

export function show(content: ComponentChild): Shown {
  const root = document.createElement("div");
  document.body.append(root);
  act(() => render(content, root));
  const get = <E extends Element = HTMLElement>(selector: string): E => {
    const found = root.querySelector<E>(selector);
    if (found === null) throw new Error(`nothing on the page fits "${selector}"`);
    return found;
  };
  return {
    root,
    get,
    all: (selector) => [...root.querySelectorAll<HTMLElement>(selector)],
    text: (selector) => get(selector).textContent ?? "",
    remove() {
      act(() => render(null, root));
      root.remove();
    },
  };
}

/** Lets the page react to what `change` does. What it returns is dropped, or a promise would make this wait for it. */
export function react(change: () => void): void {
  act(() => {
    change();
  });
}
