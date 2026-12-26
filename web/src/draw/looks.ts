/** The look of the next drawing of each kind: what the trader chose last for this kind. */

import { stored } from "../settings.ts";
import { readLook } from "./document.ts";
import type { Look } from "./drawing.ts";
import { TOOLS, type ToolKind } from "./tools.ts";

type Looks = Readonly<Partial<Record<ToolKind, Look>>>;

const PLAIN: Look = { color: "white", width: 1, isDashed: false };
/** Until the trader has chosen something. */
const FIRST: Looks = {
  "fib-retracement": { ...PLAIN, color: "lemon" },
  "date-and-price-range": { ...PLAIN, color: "grey" },
  rectangle: { ...PLAIN, color: "grey" },
};

const chosen = stored<Looks>(localStorage, "drawing-looks", {}, readLooks);

export const lookFor = (kind: ToolKind): Look => chosen.peek()[kind] ?? FIRST[kind] ?? PLAIN;

export function rememberLook(kind: ToolKind, look: Look): void {
  chosen.value = { ...chosen.peek(), [kind]: look };
}

function readLooks(raw: unknown): Looks | null {
  if (!isFields(raw)) return null;
  return Object.fromEntries(
    TOOLS.flatMap(({ kind }) => {
      const look = raw[kind];
      return isFields(look) ? [[kind, readLook({ ...look, dashed: look["isDashed"] })]] : [];
    }),
  );
}

function isFields(raw: unknown): raw is Readonly<Record<string, unknown>> {
  return typeof raw === "object" && raw !== null && !Array.isArray(raw);
}
