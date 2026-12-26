/** The key that brings the trader back to the newest bar. It is there only while he looks at older ones. */

import type { ChartCore } from "./core.ts";
import { isFollowing } from "./writer.ts";

/** Shows the key when it is needed, until the result is called. */
export function showLatestKey(
  root: HTMLElement,
  { chart, onPaint, showLatest }: Pick<ChartCore, "chart" | "onPaint" | "showLatest">,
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
    const isUseless = isFollowing(chart);
    if (key.hidden !== isUseless) key.hidden = isUseless;
  });
  return () => {
    stop();
    key.remove();
  };
}
