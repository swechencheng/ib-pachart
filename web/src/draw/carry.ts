/** Takes the last steps of a book over a refresh of the page, so that undo goes on. For this tab only. */

import type { Steps } from "./book.ts";
import { type DrawingsDocument, type Fields, isFields, readDocument, writeDocument } from "./document.ts";
import { areSameDrawings, type Drawing } from "./drawing.ts";

type List = readonly Drawing[];

export interface Carried {
  readonly month: string;
  readonly steps: Steps;
  /** What the server had when the page went away, in the prices of the steps; null when nobody knows. */
  readonly saved: List | null;
}

const keyOf = (family: string): string => `pachart.drawing-steps.${family}`;

export function carrySteps(family: string, { month, steps, saved }: Carried, tickSize: number, storage = sessionStorage): void {
  if (steps.past.length === 0 && steps.future.length === 0) return;
  const write = (list: List): DrawingsDocument["drawings"] => writeDocument(month, list, tickSize).drawings;
  const { past, present, future } = steps;
  const carried = {
    month,
    past: past.map(write),
    present: write(present),
    future: future.map(write),
    saved: saved === null ? null : write(saved),
  };
  try {
    storage.setItem(keyOf(family), JSON.stringify(carried));
  } catch {
    // Storage is full or blocked. The drawings are on the server, only undo starts anew.
  }
}

/**
 * Null unless nobody else has changed the drawings since. `onServer` is what the server has now: what the page had
 * when it went away, or what the server had then. In that case the last change of the page got lost on its way.
 */
export function takeSteps(family: string, month: string, onServer: List, tickSize: number, storage = sessionStorage): Steps | null {
  try {
    const raw: unknown = JSON.parse(storage.getItem(keyOf(family)) ?? "null");
    dropSteps(family, storage);
    if (!isFields(raw) || raw["month"] !== month) return null;
    const { steps, saved } = readCarried(raw, month, tickSize);
    const isUnchanged = areSameDrawings(steps.present, onServer) || (saved !== null && areSameDrawings(saved, onServer));
    return isUnchanged ? steps : null;
  } catch {
    return null; // damaged or blocked: undo starts anew
  }
}

/** For a page that has not gone away after all. */
export function dropSteps(family: string, storage = sessionStorage): void {
  try {
    storage.removeItem(keyOf(family));
  } catch {
    // Blocked: then there is nothing to drop.
  }
}

/** Throws when something is damaged. */
function readCarried({ past, present, future, saved }: Fields, month: string, tickSize: number): Carried {
  const read = (drawings: unknown): List => {
    const document = readDocument({ version: 1, month, shift: 0, drawings }, tickSize);
    if (document === null) throw new TypeError("a step is damaged");
    return document.drawings;
  };
  if (!Array.isArray(past) || !Array.isArray(future)) throw new TypeError("the steps are damaged");
  const steps = { past: past.map(read), present: read(present), future: future.map(read) };
  return { month, steps, saved: saved === null ? null : read(saved) };
}
