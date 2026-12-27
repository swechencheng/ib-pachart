/** A trader who pulls lines and a server that does anything at any time, for the test at random. */

import { connectServer } from "../../src/net/api.ts";
import type { Grip } from "../../src/orders/rows.ts";
import { withWishes } from "../../src/orders/wishes.ts";
import type { Ack, Command, Group, Leg } from "../../src/protocol.ts";
import * as state from "../../src/state.ts";
import { type OrderLine, orderLines } from "../../src/trade/lines.ts";
import { answerQuestion, CONTRACT, MES, positionOf } from "../fake_page.ts";
import { group, leg, tradeOf } from "./build.ts";
import { answered, openView, type View } from "./view.ts";

/** A line in the hand of the trader. */
export interface Hold {
  readonly grip: Grip;
  readonly key: string;
  readonly orderIds: readonly number[];
  readonly price: number;
}
/** A command that has been sent and not answered. */
interface Sent {
  readonly command: Command;
  readonly answer: (isOk: boolean) => void;
}
export interface Story {
  readonly view: View;
  /** A whole number from `from` to `to`; the same ones for the same seed. */
  readonly dice: (from: number, to: number) => number;
  readonly sent: Command[];
  waiting: readonly Sent[];
  groups: readonly Group[];
  hold: Hold | null;
  /** What the last act of the trader has to send, at once or after a yes. */
  due: Command | null;
  /** Where the trader has dropped orders and the server does not show it yet, with the command that says so. */
  wishes: ReadonlyMap<number, Extract<Command, { c: "move" }>>;
  nextId: number;
}
type Act = (story: Story) => void | Promise<void>;

export function begin(seed: number): Story {
  let value = seed * 7919;
  const dice = (from: number, to: number): number => {
    value = (value * 48_271) % 2_147_483_647;
    return from + (value % (to - from + 1));
  };
  const story: Story = { view: openView(), dice, sent: [], waiting: [], groups: [], hold: null, due: null, wishes: new Map(), nextId: 10 };
  const refuse = (): Promise<Ack> => Promise.reject(new Error("nobody has asked for this"));
  const command = (sent: Command): Promise<Ack> => {
    story.sent.push(sent);
    return new Promise((resolve) => {
      const answer = (ok: boolean): void => resolve({ t: "ack", id: "1", ok, code: ok ? "" : "gone", text: ok ? "" : "No." });
      story.waiting = [...story.waiting, { command: story.due ?? sent, answer }];
    });
  };
  connectServer({ watch: () => undefined, command, switchAccount: refuse, rollNow: refuse, nowMs: () => 0 });
  return story;
}

// --- the server -----------------------------------------------------------------------------------------

/** Tells the page what is there now. */
function tell(story: Story, groups: readonly Group[], link: "ready" | "down" = "ready"): void {
  story.groups = groups.filter(({ legs }) => legs.length > 0);
  const legs = new Map(story.groups.flatMap((item) => item.legs.map((one) => [one.orderId, one] as const)));
  story.wishes = new Map([...story.wishes].filter(([id, { price }]) => legs.has(id) && legs.get(id)?.asked !== price));
  const open = story.groups.reduce((sum, item) => sum + (item.contractId === CONTRACT.id ? item.open : 0), 0);
  state.trade.value = tradeOf(story.groups, { link, positions: open === 0 ? [] : [positionOf(open)] });
}
export function changeLegs(story: Story, change: (item: Leg) => Leg): void {
  tell(story, story.groups.map((of) => ({ ...of, legs: of.legs.map(change) })));
}
/** Changes one order, more often one that is in the hand. */
function changeOne(story: Story, change: (item: Leg) => Partial<Leg>): void {
  const { groups, hold, dice } = story;
  const legs = groups.flatMap((item) => item.legs);
  const held = legs.filter(({ orderId }) => hold?.orderIds.includes(orderId) === true);
  const choice = held.length > 0 && dice(0, 1) === 1 ? held : legs;
  const chosen = choice[dice(0, Math.max(0, choice.length - 1))];
  changeLegs(story, (item) => (item === chosen ? tidy({ ...item, ...change(item) }) : item));
}
/** The server asks for no price that the order has already. */
const tidy = (item: Leg): Leg => ({ ...item, asked: item.asked === item.price ? null : item.asked });
const priceOf = ({ price }: Leg): number => price ?? 27600;

/** The new state comes before the answer. */
export async function answer(story: Story, isOk: boolean): Promise<void> {
  const [first, ...others] = story.waiting;
  if (first === undefined) return;
  const { command } = first;
  story.waiting = others;
  const carriedOut = (item: Leg): Leg => {
    if (command.c === "move" && command.orderIds.includes(item.orderId)) return tidy({ ...item, asked: command.price });
    return command.c === "cancel" && command.orderIds.includes(item.orderId) ? { ...item, status: "cancelling" } : item;
  };
  if (isOk) changeLegs(story, carriedOut);
  story.wishes = new Map([...story.wishes].filter(([, wish]) => wish !== command));
  first.answer(isOk);
  await answered();
}

const STATES = ["working", "working", "changing", "sending", "pending", "cancelling", "unknown"] as const;
const shows = (id: number) => (): void => void (state.market.value = { symbol: "MES", instrument: MES, contract: { ...CONTRACT, id }, roll: null });
export const showContract = shows(CONTRACT.id);

export const SERVER: Readonly<Record<string, Act>> = {
  "adds a trade"(story) {
    const { dice, groups } = story;
    if (groups.length >= 5) return;
    const first = (story.nextId += 10);
    const [isOpen, quantity] = [dice(0, 1) === 1, dice(1, 2)];
    const values = { quantity, status: isOpen ? "working" : "held" } as const;
    const exits = [leg(first + 1, "target", 27660 + 4 * dice(0, 1), values), leg(first + 2, "stop", 27600 + 4 * dice(0, 1), values)];
    const entry = leg(first, "entry", 27648 + 2 * dice(0, 1), { quantity });
    const contractId = dice(0, 9) === 0 ? 7 : CONTRACT.id;
    tell(story, [...groups, group(`g${first}`, isOpen ? exits : [entry, ...exits], { quantity, open: isOpen ? quantity : 0, contractId })]);
  },
  confirms: (story) => changeOne(story, ({ asked, price }) => ({ price: asked ?? price, asked: null })),
  "gives a change up": (story) => changeOne(story, () => ({ asked: null })),
  "moves an order by itself": (story) => changeOne(story, (item) => ({ price: priceOf(item) + 4 * story.dice(-1, 1) })),
  "brings two orders together"(story) {
    const [one, other] = [story.dice(0, 4), story.dice(0, 4)].map((index) => story.groups[index]);
    const priceOfSame = ({ role }: Leg): number | null => other?.legs.find((item) => item.role === role)?.price ?? null;
    const legs = one?.legs.map((item) => tidy({ ...item, price: priceOfSame(item) ?? item.price }));
    tell(story, story.groups.map((item) => (item === one && legs !== undefined ? { ...item, legs } : item)));
  },
  "asks for another price by itself": (story) => changeOne(story, (item) => ({ asked: priceOf(item) + 4 * story.dice(1, 2) })),
  "changes a state": (story) => changeOne(story, () => ({ status: STATES[story.dice(0, 6)] ?? "working" })),
  "fills a part": (story) => changeOne(story, ({ quantity }) => ({ filled: quantity - 1 })),
  "fills an entry"(story) {
    const entry = story.groups.find(({ open }) => open === 0);
    const exits = entry?.legs.filter(({ role }) => role !== "entry").map((item): Leg => ({ ...item, status: "working" })) ?? [];
    tell(story, story.groups.map((item) => (item === entry ? { ...item, open: item.quantity, legs: exits } : item)));
  },
  "ends a trade": (story) => tell(story, story.groups.filter((_, index) => index !== story.dice(0, 4))),
  "starts or stops closing": (story) => tell(story, story.groups.map((item, index) => (index === story.dice(0, 9) ? { ...item, isClosing: !item.isClosing } : item))),
  "starts or stops closing a part": (story) =>
    tell(story, story.groups.map((item, index) => (index === story.dice(0, 9) ? { ...item, isShrinking: !item.isShrinking } : item))),
  "loses the broker": (story) => tell(story, story.groups, "down"),
  "finds the broker again": (story) => tell(story, story.groups),
  "accepts a command": (story) => answer(story, true),
  "accepts one more command": (story) => answer(story, true),
  "refuses a command": (story) => answer(story, false),
  "sees the market move": ({ dice }) => void (state.lastPrice.value = state.bid.value = state.ask.value = 27640 + dice(-12, 12)),
  "shows another contract": shows(7),
  "shows the contract again": showContract,
};

// --- the trader -----------------------------------------------------------------------------------------

/** The lines as the trader sees them: a dropped price counts at once. */
export const linesOf = ({ groups, wishes }: Story): readonly OrderLine[] =>
  orderLines(withWishes(groups, new Map([...wishes].map(([id, { price }]) => [id, price]))), state.market.value?.contract.id ?? 0);
export const livingOf = ({ groups }: Story): readonly Leg[] =>
  groups.filter(({ contractId }) => contractId === state.market.value?.contract.id).flatMap(({ legs }) => legs);
/** An order in one of these states takes no other price. */
const UNSETTLED: readonly Leg["status"][] = ["sending", "pending", "cancelling", "unknown"];
/** Where an order is going to be as far as the trader knows. */
export const goalOf = ({ wishes }: Story, { orderId, asked, price }: Leg): number | null => wishes.get(orderId)?.price ?? asked ?? price;

export const TRADER: Readonly<Record<string, Act>> = {
  grabs(story) {
    const { view, dice, hold } = story;
    const rows = view.scene.rows.value.filter(({ grip }) => grip !== null);
    const row = rows[dice(0, Math.max(0, rows.length - 1))];
    const line = linesOf(story).find(({ key }) => key === row?.key);
    if (hold !== null || state.question.value !== null || row === undefined || row.grip === null || line === undefined) return;
    story.hold = { grip: row.grip, key: row.key, orderIds: line.orderIds, price: row.price };
    pull(story, row.price);
  },
  pulls: (story) => pull(story, (story.hold?.price ?? 0) + story.dice(-9, 9)),
  "pulls to where others are": (story) => pull(story, [27600, 27604, 27648, 27650, 27660, 27664][story.dice(0, 5)] ?? 0),
  async "lets go"(story) {
    const { hold, view } = story;
    if (hold === null) return;
    const isWrong = view.rowOf(hold.key).state === "wrong";
    const orderIds = inHandOf(story).flatMap((line) => line.orderIds);
    const isNew = livingOf(story).some((item) => orderIds.includes(item.orderId) && goalOf(story, item) !== hold.price);
    story.hold = null;
    if (isNew && !isWrong) {
      const command = { c: "move", orderIds, price: hold.price } as const;
      story.due = command;
      story.wishes = new Map([...story.wishes, ...orderIds.map((id) => [id, command] as const)]);
    }
    hold.grip.drop();
    await answered();
  },
  "presses Escape"(story) {
    story.hold?.grip.cancel();
    story.hold = null;
  },
  async "presses a cross"(story) {
    const { view, dice, hold } = story;
    const rows = view.scene.rows.value.filter(({ kind }) => kind === "order");
    const row = rows[dice(0, Math.max(0, rows.length - 1))];
    const line = linesOf(story).find((item) => item.key === row?.key);
    const [key] = row?.keys ?? [];
    if (hold !== null || state.question.value !== null || line === undefined || key === undefined || key.obstacle !== "") return;
    story.due = { c: "cancel", orderIds: line.orderIds, force: line.role === "stop" && !line.isWaiting };
    key.press();
    await answered();
  },
  async "answers a question"(story) {
    if (state.question.value === null) return;
    const isYes = story.dice(0, 1) === 1;
    const { due } = story;
    if (!isYes) {
      story.wishes = new Map([...story.wishes].filter(([, wish]) => wish !== due));
      story.due = null;
    }
    answerQuestion(isYes);
    await answered();
  },
};

function pull(story: Story, price: number): void {
  if (story.hold === null) return;
  story.hold = { ...story.hold, price };
  story.hold.grip.move(price);
}

/** The lines that hold what was grabbed; none when it has fallen out of the hand. */
export function inHandOf(story: Story): readonly OrderLine[] {
  const ids = story.hold?.orderIds ?? [];
  const lines = linesOf(story).filter(({ status, orderIds }) => !UNSETTLED.includes(status) && orderIds.some((id) => ids.includes(id)));
  const isGoing = story.groups.some((item) => (item.isClosing || item.isShrinking) && lines.some(({ groupIds }) => groupIds.includes(item.id)));
  return isGoing || state.trade.value?.link !== "ready" ? [] : lines;
}
