/** The element that a chart of the library fills. */
export function appendCanvas(root: HTMLElement): HTMLElement {
  const canvas = document.createElement("div");
  canvas.className = "chart-canvas";
  root.append(canvas);
  return canvas;
}
