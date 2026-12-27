/** The key that brings the trader back to the newest bar. It is there only while the picture does not show it. */

import type { ChartCore } from "./core.ts";

/** Shows the key when it is needed, until the result is called. */
export function showLatestKey(
  root: HTMLElement,
  { isLatestShown, onPaint, showLatest }: Pick<ChartCore, "isLatestShown" | "onPaint" | "showLatest">,
): () => void {
  const key = document.createElement("button");
  key.type = "button";
  key.className = "latest";
  key.textContent = "Latest";
  key.title = "Back to the newest bar";
  key.hidden = true;
  key.addEventListener("click", showLatest);
  root.append(key);
  const stop = onPaint(() => {
    const isUseless = isLatestShown();
    if (key.hidden !== isUseless) key.hidden = isUseless;
  });
  return () => {
    stop();
    key.remove();
  };
}
