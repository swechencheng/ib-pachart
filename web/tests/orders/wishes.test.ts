import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { createWishes, type Wishes, withWishes } from "../../src/orders/wishes.ts";
import type { Leg } from "../../src/protocol.ts";
import { trade } from "../../src/state.ts";
import { group, leg, tradeOf } from "./build.ts";

let wishes: Wishes;

/** The server says how two stops of one line are now. */
const say = (values: Partial<Leg> = {}): void => {
  trade.value = tradeOf([group("a", [leg(1, "stop", 100, values)]), group("b", [leg(2, "stop", 100, values)])]);
};

const shown = (): Record<string, number> => Object.fromEntries(wishes.prices.value);

/** A command whose answer the test decides. */
function command(): { readonly sent: Promise<boolean>; readonly answer: (isAccepted: boolean) => Promise<void> } {
  let resolve: (isAccepted: boolean) => void = () => undefined;
  const sent = new Promise<boolean>((done) => {
    resolve = done;
  });
  return {
    sent,
    answer: async (isAccepted) => {
      resolve(isAccepted);
      await vi.advanceTimersByTimeAsync(0);
    },
  };
}

beforeEach(() => {
  vi.useFakeTimers();
  say();
  wishes = createWishes();
});

afterEach(() => {
  wishes.dispose();
  vi.useRealTimers();
});

test("a wish is shown for each order of the line from the moment it is dropped", () => {
  wishes.add([1, 2], 104, command().sent);

  expect(shown()).toEqual({ 1: 104, 2: 104 });
});

test("a refused wish disappears", async () => {
  const { sent, answer } = command();
  wishes.add([1, 2], 104, sent);

  await answer(false);

  expect(shown()).toEqual({});
});

test("a wish disappears when the server shows it itself, even before the answer", () => {
  wishes.add([1, 2], 104, command().sent);

  say({ asked: 104, status: "changing" });

  expect(shown()).toEqual({});
});

test("news about other things do not take away a wish without an answer", () => {
  wishes.add([1, 2], 104, command().sent);

  say({ note: "something else" });

  expect(shown()).toEqual({ 1: 104, 2: 104 });
});

test("an accepted wish stays until the server has said how the order is now", async () => {
  const { sent, answer } = command();
  wishes.add([1], 104, sent);

  await answer(true);
  expect(shown()).toEqual({ 1: 104 });

  say(); // the broker refused it at once: the order is as before
  expect(shown()).toEqual({});
});

test("an accepted wish the state already shows is not kept", async () => {
  const { sent, answer } = command();
  wishes.add([1], 104, sent);
  say({ price: 104 });

  await answer(true);

  expect(shown()).toEqual({});
});

test("an accepted wish does not stay for ever when the server has nothing to say", async () => {
  const { sent, answer } = command();
  wishes.add([1], 104, sent);
  await answer(true);

  await vi.advanceTimersByTimeAsync(2000);

  expect(shown()).toEqual({});
});

test("a newer wish wins over the answer to the older one", async () => {
  const [first, second] = [command(), command()];
  wishes.add([1, 2], 104, first.sent);
  wishes.add([1, 2], 108, second.sent);

  await first.answer(false);
  say({ asked: 104, status: "changing" });
  expect(shown()).toEqual({ 1: 108, 2: 108 });

  say({ asked: 108, status: "changing" });
  expect(shown()).toEqual({});
});

test("the wish for one order leaves that for another alone", () => {
  wishes.add([1], 104, command().sent);
  wishes.add([2], 96, command().sent);

  expect(shown()).toEqual({ 1: 104, 2: 96 });
});

test("the answer to one command says nothing about another", async () => {
  const { sent, answer } = command();
  wishes.add([1], 104, sent);
  wishes.add([2], 96, command().sent);

  await answer(true);
  say();

  expect(shown()).toEqual({ 2: 96 });
});

test("an older answer does not shorten the time of a newer one", async () => {
  const [first, second] = [command(), command()];
  wishes.add([1], 104, first.sent);
  wishes.add([2], 96, second.sent);
  await first.answer(true);
  await vi.advanceTimersByTimeAsync(1500);
  await second.answer(true);

  await vi.advanceTimersByTimeAsync(1500);
  expect(shown()).toMatchObject({ 2: 96 });

  await vi.advanceTimersByTimeAsync(500);
  expect(shown()).toEqual({});
});

test("a wish for an order that has ended is forgotten", () => {
  wishes.add([1, 2], 104, command().sent);

  trade.value = tradeOf([group("b", [leg(2, "stop", 100)])]);

  expect(shown()).toEqual({ 2: 104 });
});

test("a command that breaks counts as refused and is reported", async () => {
  const report = vi.spyOn(console, "error").mockImplementation(() => undefined);
  wishes.add([1], 104, Promise.reject(new Error("no connection")));

  await vi.advanceTimersByTimeAsync(0);

  expect(shown()).toEqual({});
  expect(report).toHaveBeenCalledOnce();
  report.mockRestore();
});

test("nothing is watched any more after the end", async () => {
  const { sent, answer } = command();
  wishes.add([1], 104, sent);
  await answer(true);

  wishes.dispose();
  say({ asked: 104 });

  expect(vi.getTimerCount()).toBe(0);
  expect(shown()).toEqual({ 1: 104 });
});

test.each([
  ["a dropped price", { asked: null }, 104, 104],
  ["a dropped price instead of the one the server knows", { asked: 102 }, 104, 104],
  ["no other price when it was dropped where it is", { asked: 102 }, 100, null],
] as const)("an order goes to %s", (_, values, wish, goal) => {
  const [first] = withWishes([group("a", [leg(1, "stop", 100, values), leg(2, "stop", 100)])], new Map([[1, wish]]));

  expect(first?.legs.map(({ price, asked }) => [price, asked])).toEqual([[100, goal], [100, null]]);
});
