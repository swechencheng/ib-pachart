/** Sizes that the elements and the canvas have in common, in CSS pixels. The style sheet gets them as properties. */

/** Between a chip and the price axis: room for what leads to its line, and for the plus. */
export const CHIP_MARGIN = 22;

/** At the right edge of the pane, where a press at the height of the plus means the plus. */
export const PLUS_WIDTH = CHIP_MARGIN;

/** The first line of the pane tells which bar is under the pointer. The chips stay below it. */
export const READOUT_HEIGHT = 30;

/** A finger needs more than a mouse. */
export const chipHeight = (isTouched: boolean): number => (isTouched ? 32 : 22);
