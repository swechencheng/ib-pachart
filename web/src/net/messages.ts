/**
 * Reads what the server says. Every field of a message must be there with the right type, so that a damaged one is
 * refused as a whole, before any part of it has reached the state.
 */

import { momentText } from "../format.ts";
import type { ServerMessage } from "../protocol.ts";

type Check = (value: unknown) => boolean;
type Kind = ServerMessage["t"];
type Fields<Message> = { readonly [Name in Exclude<keyof Message, "t">]-?: Check };
type Shapes = { readonly [K in Kind]: Fields<Extract<ServerMessage, { readonly t: K }>> };

const isNumber: Check = (value) => typeof value === "number";
const isText: Check = (value) => typeof value === "string";
const isFlag: Check = (value) => typeof value === "boolean";
const isList: Check = Array.isArray;
const isObject = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);
const orNull = (check: Check): Check => (value) => value === null || check(value);
const optional = (check: Check): Check => (value) => value === undefined || check(value);

const SHAPES: Shapes = {
  hello: {
    version: isNumber,
    build: isText,
    nowMs: isNumber,
    canTrade: isFlag,
    address: isText,
    isSimulated: isFlag,
    instruments: isList,
    defaultSymbol: isText,
  },
  status: { feed: isText, reason: isText, markets: isObject },
  snap: {
    seq: isNumber,
    symbol: isText,
    nowMs: isNumber,
    contract: isObject,
    roll: orNull(isObject),
    bars: isObject,
    finalBar: isNumber,
    sessions: isList,
    bid: orNull(isNumber),
    ask: orNull(isNumber),
    signal: orNull(isObject),
  },
  live: {
    seq: isNumber,
    symbol: isText,
    nowMs: isNumber,
    bars: optional(isList),
    finalBar: optional(isNumber),
    quote: optional(isList),
    signal: optional(orNull(isObject)),
  },
  trade: {
    account: isText,
    link: isText,
    reason: isText,
    other: orNull(isObject),
    positions: isList,
    groups: isList,
    armed: isList,
    fills: isList,
    day: isObject,
    flatten: orNull(isObject),
    alerts: isList,
    limits: isObject,
  },
  ack: { id: isText, ok: isFlag, code: isText, text: isText },
  note: { level: isText, text: isText, nowMs: isNumber },
  pong: { echoMs: isNumber, nowMs: isNumber },
};

/** A moment in a text for people, in epoch seconds. Outside of texts JSON has no brace with a number behind it. */
const MOMENT = /\{(\d{10})\}/g;

/** Moments in texts come out as local times, for people. Throws an error that says what is wrong with the message. */
export function readMessage(text: string, nowMs: number): ServerMessage {
  const raw = parse(text.replace(MOMENT, (_, seconds: string) => momentText(Number(seconds), nowMs)));
  check(raw);
  return raw;
}

function parse(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    throw new Error(`not JSON: ${text.slice(0, 100)}`);
  }
}

function check(raw: unknown): asserts raw is ServerMessage {
  if (!isObject(raw)) throw new Error("no message");
  const kind = raw["t"];
  if (!isKind(kind)) throw new Error(`unknown kind ${JSON.stringify(kind)}`);
  const wrong = Object.entries(SHAPES[kind]).find(([name, isRight]) => !isRight(raw[name]));
  if (wrong !== undefined) throw new Error(`${kind}.${wrong[0]} is missing or of the wrong type`);
}

function isKind(value: unknown): value is Kind {
  return typeof value === "string" && Object.hasOwn(SHAPES, value);
}
