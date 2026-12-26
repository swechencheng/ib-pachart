// @vitest-environment happy-dom
import { expect, test } from "vitest";
import { readMessage } from "../../src/net/messages.ts";
import * as says from "./server_says.ts";

test.each([
  says.hello(),
  says.status(),
  says.snap(1),
  says.live(2),
  says.live(3, { bars: says.running(27_612), finalBar: 0, quote: [null, 27_612], signal: null }),
  says.trade(),
  says.trade({ other: { account: "real", text: "MES +1" }, flatten: { at: 5, isKept: false } }),
  { t: "ack", id: "1", ok: false, code: "limit", text: "no" },
  { t: "note", level: "warn", text: "careful", nowMs: 1 },
  { t: "pong", echoMs: 1.5, nowMs: 2 },
])("reads what the server writes: $t", (message) => {
  expect(readMessage(JSON.stringify(message))).toEqual(message);
});

test("a field nobody knows yet does no harm", () => {
  const text = JSON.stringify({ t: "pong", echoMs: 1, nowMs: 2, extra: "x" });

  expect(readMessage(text)).toMatchObject({ echoMs: 1, nowMs: 2 });
});

test.each([
  ["{", "not JSON"],
  ["7", "no message"],
  ["null", "no message"],
  ["[]", "no message"],
  ['{"t":"offer"}', 'unknown kind "offer"'],
  ['{"t":"constructor"}', 'unknown kind "constructor"'],
  ['{"t":"pong","echoMs":1}', "pong.nowMs"],
  ['{"t":"pong","echoMs":1,"nowMs":"2"}', "pong.nowMs"],
  [JSON.stringify({ ...says.snap(1), bars: null }), "snap.bars"],
  [JSON.stringify(says.live(1, { bars: "x" as never })), "live.bars"],
  [JSON.stringify(says.trade({ armed: {} as never })), "trade.armed"],
])("refuses %s and says what is wrong", (text, reason) => {
  expect(() => readMessage(text)).toThrow(reason);
});
