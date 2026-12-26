/**
 * For the bars of the drawings: a press with the mouse gives them no focus, or the space bar would press the same key
 * again. A field of the page that has the focus loses it, so that Escape and Delete belong to the drawings.
 */
export function freeKeyboard(event: MouseEvent): void {
  event.preventDefault();
  if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
}
