/**
 * Choices of the trader that outlive a refresh. How the charts look and which exits he likes are kept for good;
 * the symbol, the number of contracts and the reverse switch only for this tab, so that a new day starts with
 * the defaults.
 */

import { effect, type Signal, signal } from "@preact/signals";
import { LEVEL_NAMES, type LevelName } from "./data/levels.ts";
import type { Hours } from "./data/sessions.ts";
import type { ExitRule, StopMode } from "./protocol.ts";

export type LevelChoice = Readonly<Record<LevelName, boolean>>;

const PREFIX = "pachart.";
const STOP_MODES: readonly StopMode[] = ["swing", "bar", "ticks"];
/** The limits of the server: it does not even answer a page with a rule beyond them. */
const MAX_TICKS = 1000;
const MAX_R = 20;

/** A signal that is written to `storage` whenever it changes. What is not valid counts as missing. */
export function stored<T>(storage: Storage, name: string, fallback: T, read: (raw: unknown) => T | null): Signal<T> {
  const state = signal(load(storage, name, read) ?? fallback);
  effect(() => save(storage, name, state.value));
  return state;
}

function load<T>(storage: Storage, name: string, read: (raw: unknown) => T | null): T | null {
  try {
    const text = storage.getItem(PREFIX + name);
    return text === null ? null : read(JSON.parse(text));
  } catch {
    return null; // blocked storage or damaged text: the default is as good
  }
}

function save(storage: Storage, name: string, value: unknown): void {
  try {
    storage.setItem(PREFIX + name, JSON.stringify(value));
  } catch {
    // Storage is full or blocked. The choice holds until the page is closed.
  }
}

const isObject = (raw: unknown): raw is Record<string, unknown> => typeof raw === "object" && raw !== null;
const isWhole = (raw: unknown, max: number): raw is number => Number.isInteger(raw) && Number(raw) >= 1 && Number(raw) <= max;

export function readHours(raw: unknown): Hours | null {
  return raw === "all" || raw === "regular" ? raw : null;
}

export function readLevels(raw: unknown): LevelChoice | null {
  if (!isObject(raw)) return null;
  return Object.fromEntries(LEVEL_NAMES.map((name) => [name, raw[name] !== false])) as Record<LevelName, boolean>;
}

export function readRule(raw: unknown): ExitRule | null {
  if (!isObject(raw)) return null;
  const { mode, ticks, r } = raw;
  const known = STOP_MODES.find((item) => item === mode);
  if (known === undefined || !isWhole(ticks, MAX_TICKS)) return null;
  if (typeof r !== "number" || !(r >= 0 && r <= MAX_R)) return null;
  return { mode: known, ticks, r };
}

export function readText(raw: unknown): string | null {
  return typeof raw === "string" && raw !== "" ? raw : null;
}

export function readQuantity(raw: unknown): number | null {
  return isWhole(raw, 1000) ? raw : null;
}

export function readSwitch(raw: unknown): boolean | null {
  return typeof raw === "boolean" ? raw : null;
}

const allLevels = Object.fromEntries(LEVEL_NAMES.map((name) => [name, true])) as Record<LevelName, boolean>;

export const hours = stored<Hours>(localStorage, "hours", "all", readHours);
export const shownLevels = stored<LevelChoice>(localStorage, "levels", allLevels, readLevels);
/** Null until the trader has chosen: then the server's default counts. */
export const exitRule = stored<ExitRule | null>(localStorage, "rule", null, readRule);
export const isPriceTicketOpen = stored<boolean>(localStorage, "priceTicket", false, readSwitch);

export const watchedSymbol = stored<string | null>(sessionStorage, "symbol", null, readText);
export const chosenQuantity = stored<number | null>(sessionStorage, "quantity", null, readQuantity);
/** An entry against the position closes it (false) or turns it around (true). */
export const isReversing = stored<boolean>(sessionStorage, "reverse", false, readSwitch);
