import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { type Commands, createCommands } from "../../src/net/commands.ts";
import type { Ack, ClientMessage } from "../../src/protocol.ts";

let sent: ClientMessage[];
let isOnline: boolean;
let commands: Commands;

const roll = (id: string): ClientMessage => ({ t: "roll", id, atMs: 1_798_000_000_000, symbol: "MES" });
const accepted = (id: string): Ack => ({ t: "ack", id, ok: true, code: "", text: "" });
const idOf = (message: ClientMessage | undefined): string => {
  if (message === undefined || !("id" in message)) throw new Error("nothing with an id was sent");
  return message.id;
};

beforeEach(() => {
  vi.useFakeTimers();
  sent = [];
  isOnline = true;
  commands = createCommands((message) => {
    if (isOnline) sent.push(message);
    return isOnline;
  });
});

afterEach(() => {
  vi.useRealTimers();
});

test("a command resolves with its own answer", async () => {
  const first = commands.send(roll);
  const second = commands.send(roll);
  const refusal: Ack = { t: "ack", id: idOf(sent[1]), ok: false, code: "limit", text: "Two losing trades" };

  commands.answered(refusal);
  commands.answered(accepted(idOf(sent[0])));

  await expect(first).resolves.toEqual(accepted(idOf(sent[0])));
  await expect(second).resolves.toEqual(refusal);
  expect(sent).toHaveLength(2);
});

test("ids are never used twice, not even by another page", () => {
  const other = createCommands((message) => sent.push(message) > 0);

  for (let count = 0; count < 50; count += 1) {
    void commands.send(roll);
    void other.send(roll);
  }

  expect(new Set(sent.map(idOf)).size).toBe(100);
  expect(sent.every((message) => /^[\w-]{8,100}$/.test(idOf(message)))).toBe(true);
});

test("without a connection nothing is sent, and the page says so at once", async () => {
  isOnline = false;

  await expect(commands.send(roll)).resolves.toMatchObject({
    ok: false,
    code: "not_connected",
    text: "Not connected. Nothing was sent.",
  });
  isOnline = true;
  vi.advanceTimersByTime(60_000);

  expect(sent).toEqual([]);
});

test("no answer within eight seconds: the outcome is unknown, and a late answer changes nothing", async () => {
  const outcome = vi.fn<(ack: Ack) => void>();
  void commands.send(roll).then(outcome);

  await vi.advanceTimersByTimeAsync(7900);
  expect(outcome).not.toHaveBeenCalled();
  await vi.advanceTimersByTimeAsync(200);
  expect(commands.answered(accepted(idOf(sent[0])))).toBe(false);
  await vi.advanceTimersByTimeAsync(10);

  expect(outcome).toHaveBeenCalledOnce();
  expect(outcome.mock.lastCall?.[0]).toMatchObject({
    ok: false,
    code: "unknown_outcome",
    text: "No answer from the server. Check your orders before you try again.",
  });
  expect(sent).toHaveLength(1);
});

test("a broken connection ends the waiting for all commands on their way", async () => {
  const first = commands.send(roll);
  const second = commands.send(roll);

  commands.abandon();

  await expect(first).resolves.toMatchObject({ ok: false, code: "unknown_outcome" });
  await expect(second).resolves.toMatchObject({ ok: false, code: "unknown_outcome" });
  expect(vi.getTimerCount()).toBe(0);
});

test("an answer nobody waits for is ignored", () => {
  expect(() => commands.answered(accepted("from another page"))).not.toThrow();
});
