/**
 * Loads and saves the drawings of one family of instruments, docs/protocol.md 5. One request at a time, and the
 * newest state wins. A store lives as long as the page: what is unsaved goes out even when the trader looks at
 * another family by then.
 */

import { effect, untracked } from "@preact/signals";
import { notify } from "../state.ts";
import { type Book, createBook } from "./book.ts";
import { carrySteps, dropSteps } from "./carry.ts";
import { createConsent } from "./consent.ts";
import { readDocument, type StoredDrawings, writeDocument } from "./document.ts";
import { areSameDrawings, type Drawing } from "./drawing.ts";
import { type Known, receive } from "./receive.ts";
import { loadDocument, saveDocument } from "./requests.ts";
import { createWorker } from "./worker.ts";

export interface StoreOptions {
  readonly family: string;
  readonly tickSize: number;
  /**
   * Delivery month of the contract on the chart: the drawings are wanted at its prices. ES and MES can show two
   * months at the same time, when one of them waits with its roll for an open trade.
   */
  readonly contractMonth: () => string;
}

export interface Store {
  readonly book: Book;
  /** Ask the server what it has, unless something is unsaved: that goes first. */
  refresh(): void;
  /** The page may be gone in a moment: send what is unsaved, and keep the last steps for after a refresh. */
  leave(): void;
}

const SAVE_AFTER_MS = 400;
/** So long after its start a server may still load the old bars that tell the price difference of two contracts. */
const PATIENCE_MS = 90_000;
const CARRIED_STEPS = 20;

export function createStore({ family, tickSize, contractMonth }: StoreOptions): Store {
  const book = createBook();
  const consent = createConsent(family);
  let known: Known | null = null;
  let isStale = false;
  /** The month on the chart when the drawings were loaded, null before that. */
  let loadedFor: string | null = null;
  /** Since when the server has not known by how much the prices have to be shifted, null when it does. */
  let unknownSince: number | null = null;
  /** On its way to the server. */
  let sending: readonly Drawing[] | null = null;
  /** The server did not take it and will not take it next time. */
  let refused: readonly Drawing[] | null = null;
  /** The warnings of the last answer. The page asks often, but the trader reads a warning only once. */
  let told: readonly string[] = [];

  const isUnsaved = (): boolean => {
    const drawings = book.drawings.peek();
    if (known === null || consent.isRefused() || drawings === refused) return false;
    return known.isDue || !areSameDrawings(known.drawings, drawings);
  };
  /** The chart has gone over to another month while a change was unsaved. That went first. */
  const isElsewhere = (): boolean => loadedFor !== null && loadedFor !== contractMonth() && !consent.isMissing();
  /** The server may know the shift in a moment. Until then nothing is shown or saved at prices that are wrong. */
  const isTooEarly = ({ month, shift }: StoredDrawings): boolean => {
    const now = performance.now();
    unknownSince = shift === null && month !== known?.month ? (unknownSince ?? now) : null;
    return unknownSince !== null && now - unknownSince < PATIENCE_MS;
  };
  const send = (month: string, drawings: readonly Drawing[]) =>
    saveDocument(family, writeDocument(month, drawings, tickSize));

  const load = async (): Promise<boolean> => {
    const month = contractMonth();
    const answer = await loadDocument(family, month);
    if (answer === null) return false;
    const stored = readDocument(answer.raw, tickSize);
    if (stored !== null && isTooEarly(stored)) return false;
    isStale = false;
    loadedFor = month;
    if (stored === null) {
      known ??= { month, drawings: book.drawings.peek(), isDue: false };
      consent.demand();
      return true;
    }
    const received = receive(book, stored, { family, tickSize, before: known, isUnsaved: isUnsaved() });
    known = received.known;
    for (const text of received.warnings.filter((warning) => !told.includes(warning))) notify("warn", text);
    told = received.warnings;
    return true;
  };
  const save = async (): Promise<boolean> => {
    if (known === null) return true;
    const before = known;
    // No await without need: a page that is going away has no time for it.
    if (consent.isMissing() && !(await consent.obtain())) return true;
    const drawings = book.drawings.peek();
    sending = drawings;
    const result = await send(before.month, drawings);
    sending = null;
    if (result === "saved") known = { month: before.month, drawings, isDue: false };
    else if (result === "moved") isStale = true;
    else if (result === "failed") known = { ...before, isDue: true }; // it may have arrived nevertheless
    else {
      refused = drawings;
      notify("bad", result === "tooLarge" ? TOO_LARGE : REFUSED);
    }
    return result !== "failed" && result !== "moved";
  };
  const worker = createWorker({
    next: () => (isStale ? load : isUnsaved() ? save : isElsewhere() ? load : null),
    onTrouble: () => notify("warn", known === null ? NOT_LOADED : NOT_SAVED),
    onRelief: () => notify("good", "The drawings are loaded and saved again."),
  });

  effect(() => {
    void book.drawings.value;
    if (untracked(isUnsaved)) worker.plan(SAVE_AFTER_MS);
  });
  return {
    book,
    refresh() {
      if (known !== null) dropSteps(family);
      isStale ||= !isUnsaved() && !consent.isMissing();
      worker.start();
    },
    leave() {
      if (known === null || consent.isMissing()) return;
      const drawings = book.drawings.peek();
      carrySteps(family, { month: known.month, steps: book.steps(CARRIED_STEPS), saved: known.drawings }, tickSize);
      if (isStale || !isUnsaved() || sending === drawings) return;
      if (worker.isBusy()) void send(known.month, drawings);
      else worker.start();
    },
  };
}

const NOT_LOADED = "The saved drawings cannot be loaded at the moment. The page keeps trying.";
const NOT_SAVED = "The drawings are not saved at the moment. The page keeps trying.";
const TOO_LARGE = "There are too many drawings to save. Delete some of them.";
const REFUSED = "The server did not accept the drawings. Your last change is not saved.";
