/** Takes the last steps of a book over a refresh of the page, so that undo goes on. For this tab only. */

import type { Steps } from "./book.ts";
import { isFields, readDocument, writeDocument } from "./document.ts";
import { areSameDrawings, type Drawing } from "./drawing.ts";

type List = readonly Drawing[];

const keyOf = (family: string): string => `pachart.drawing-steps.${family}`;

export function carrySteps(family: string, month: string, steps: Steps, tickSize: number, storage = sessionStorage): void {
  if (steps.past.length === 0 && steps.future.length === 0) return;
  const write = (list: List): unknown => writeDocument(month, list, tickSize).drawings;
  const { past, present, future } = steps;
  try {
    storage.setItem(
      keyOf(family),
      JSON.stringify({ month, past: past.map(write), present: write(present), future: future.map(write) }),
    );
  } catch {
    // Storage is full or blocked. The drawings are on the server, only undo starts anew.
  }
}

/** Null unless the page went away with exactly the drawings that the server has now. */
export function takeSteps(family: string, month: string, present: List, tickSize: number, storage = sessionStorage): Steps | null {
  try {
    const carried: unknown = JSON.parse(storage.getItem(keyOf(family)) ?? "null");
    storage.removeItem(keyOf(family));
    const steps = readSteps(carried, month, tickSize);
    return steps !== null && areSameDrawings(steps.present, present) ? steps : null;
  } catch {
    return null; // damaged or blocked: undo starts anew
  }
}

/** Throws for steps that are damaged. */
function readSteps(raw: unknown, month: string, tickSize: number): Steps | null {
  if (!isFields(raw) || raw["month"] !== month) return null;
  const read = (drawings: unknown): List => {
    const document = readDocument({ version: 1, month, shift: 0, drawings }, tickSize);
    if (document === null) throw new TypeError("a step is damaged");
    return document.drawings;
  };
  const { past, present, future } = raw;
  if (!Array.isArray(past) || !Array.isArray(future)) return null;
  return { past: past.map(read), present: read(present), future: future.map(read) };
}
