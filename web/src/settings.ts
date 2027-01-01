/**
 * Choices of the trader that outlive a refresh. How the charts look and which exits he likes are kept for good;
 * the symbol, the number of contracts and the reverse switch only for this tab, so that a new day starts with
 * the defaults.
 */

import { effect, type Signal, signal } from "@preact/signals";
import { LEVEL_NAMES, type LevelName } from "./data/levels.ts";
import type { Hours } from "./data/sessions.ts";
import type { AccountKind, StopMode } from "./protocol.ts";

export type LevelChoice = Readonly<Record<LevelName, boolean>>;

/** The exits the trader likes. A distance in ticks counts for one index: there is one for each `family` he has typed it for. */
export interface RuleChoice {
  readonly mode: StopMode;
  readonly ticks: Readonly<Record<string, number>>;
  readonly r: number;
}

/** How many contracts an entry has, for each account by itself: a size tried on paper must not reach real money. */
export type QuantityChoice = Readonly<Partial<Record<AccountKind, number>>>;

const PREFIX = "pachart.";
const STOP_MODES: readonly StopMode[] = ["swing", "bar", "ticks"];
/** The one distance of older versions of this page was made for the S&P. */
const OLD_FAMILY = "ES";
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
const areWhole = (raw: unknown, max: number): raw is Readonly<Record<string, number>> =>
  isObject(raw) && Object.values(raw).every((item) => isWhole(item, max));

export function readHours(raw: unknown): Hours | null {
  return raw === "all" || raw === "regular" ? raw : null;
}

export function readLevels(raw: unknown): LevelChoice | null {
  if (!isObject(raw)) return null;
  return Object.fromEntries(LEVEL_NAMES.map((name) => [name, raw[name] !== false])) as Record<LevelName, boolean>;
}

export function readRule(raw: unknown): RuleChoice | null {
  if (!isObject(raw)) return null;
  const { mode, ticks, r } = raw;
  const known = STOP_MODES.find((item) => item === mode);
  const distances = isWhole(ticks, MAX_TICKS) ? { [OLD_FAMILY]: ticks } : ticks;
  if (known === undefined || !areWhole(distances, MAX_TICKS)) return null;
  if (typeof r !== "number" || !(r >= 0 && r <= MAX_R)) return null;
  return { mode: known, ticks: distances, r };
}

export function readText(raw: unknown): string | null {
  return typeof raw === "string" && raw !== "" ? raw : null;
}

export function readQuantity(raw: unknown): QuantityChoice | null {
  return areWhole(raw, 1000) ? raw : null;
}

export function readSwitch(raw: unknown): boolean | null {
  return typeof raw === "boolean" ? raw : null;
}

const allLevels = Object.fromEntries(LEVEL_NAMES.map((name) => [name, true])) as Record<LevelName, boolean>;

export const hours = stored<Hours>(localStorage, "hours", "all", readHours);
export const shownLevels = stored<LevelChoice>(localStorage, "levels", allLevels, readLevels);
/** Under a new name: the switch that stored the old one, "barCount", did not tell whether it was on, so "off" need not have been meant. */
export const isBarCountShown = stored<boolean>(localStorage, "barNumbers", true, readSwitch);
/** Null until the trader has chosen: then the server's default counts. */
export const chosenRule = stored<RuleChoice | null>(localStorage, "rule", null, readRule);
export const isPriceTicketOpen = stored<boolean>(localStorage, "priceTicket", false, readSwitch);

export const watchedSymbol = stored<string | null>(sessionStorage, "symbol", null, readText);
export const chosenQuantity = stored<QuantityChoice>(sessionStorage, "quantity", {}, readQuantity);
/** An entry against the position closes it (false) or turns it around (true). */
export const isReversing = stored<boolean>(sessionStorage, "reverse", false, readSwitch);
