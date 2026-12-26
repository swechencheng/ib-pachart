/** The pictures on the keys of the drawings, all in one style: 18 by 18, thin round strokes in the colour of the key. */

import type { JSX } from "preact";
import type { ToolKind } from "./tools.ts";

export type IconName = ToolKind | "thin" | "medium" | "thick" | "dashed" | "write" | "locked" | "open" | "copy" | "delete";

/** A point that the trader sets. */
const dot = (x: number, y: number): string => `M${x - 1.6} ${y}a1.6 1.6 0 1 0 3.2 0a1.6 1.6 0 1 0-3.2 0`;

const PATHS: Readonly<Record<IconName, string>> = {
  "trend-line": `M4.2 13.8 13.8 4.2${dot(3, 15)}${dot(15, 3)}`,
  ray: `M4.3 13.7 7.7 10.3M10.3 7.7 16 2${dot(3, 15)}${dot(9, 9)}`,
  "horizontal-line": `M1 9h6.4M10.6 9H17${dot(9, 9)}`,
  "horizontal-ray": `M4.6 9H17${dot(3, 9)}`,
  "parallel-channel": "M2 11.5 12 2.5M6 15.5l10-9",
  "fib-retracement": "M2 3h14M2 8h14M2 11h14M2 15h14",
  "long-position": "M3 11h12v4H3zM9 11V3M6 6l3-3 3 3",
  "short-position": "M3 7h12V3H3zM9 7v8M6 12l3 3 3-3",
  "date-and-price-range": "M4 14V3M1.8 5.2 4 3l2.2 2.2M4 14h11M12.8 11.8 15 14l-2.2 2.2",
  arrow: "M3 15 15 3M8.5 3H15v6.5",
  rectangle: "M3 4.5h12v9H3z",
  text: "M4 6V4h10v2M9 4v10.5M7 14.5h4",
  thin: "M3 9h12",
  medium: "M3 9h12",
  thick: "M3 9h12",
  dashed: "M2 9h3.5M7.5 9H11M13 9h3",
  write: "M3 15l.8-3.4L12.4 3 15 5.6 6.4 14.2zM10.6 4.8l2.6 2.6",
  locked: "M4.5 8.5h9V15h-9zM6.2 8.5V6a2.8 2.8 0 0 1 5.6 0v2.5",
  open: "M4.5 8.5h9V15h-9zM6.2 8.5V5a2.8 2.8 0 0 1 5.4-1",
  copy: "M6.5 6.5H15V15H6.5zM11.5 6.5V3H3v8.5h3.5",
  delete: "M3.5 5h11M7 5V3h4v2M5 5l.8 10h6.4L13 5",
};

export function Icon({ name }: { readonly name: IconName }): JSX.Element {
  return (
    <svg viewBox="0 0 18 18" aria-hidden="true" data-icon={name}>
      <path d={PATHS[name]} />
    </svg>
  );
}
