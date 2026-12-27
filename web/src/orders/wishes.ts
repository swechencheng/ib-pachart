/**
 * Prices at which the trader has dropped a line and which the server does not show yet. They bridge the time from
 * the release to the next state of the server, so that the line does not jump back in between.
 */

import { computed, effect, type ReadonlySignal, signal, untracked } from "@preact/signals";
import type { Group, Leg, Trade } from "../protocol.ts";
import { trade } from "../state.ts";

/** After an accepted command the server tells the new state within milliseconds, when there is one. */
const PATIENCE_MS = 2000;

export interface Wishes {
  /** By order id. */
  readonly prices: ReadonlySignal<ReadonlyMap<number, number>>;
  /** Show `price` for these orders while `command` is on its way. A newer wish replaces an older one. */
  add(orderIds: readonly number[], price: number, command: Promise<boolean>): void;
  dispose(): void;
}

interface Wish {
  readonly orderId: number;
  readonly price: number;
  /** Which command it belongs to: the answer to an older one does not concern it. */
  readonly command: number;
  readonly isAccepted: boolean;
}

export function createWishes(): Wishes {
  const wishes = signal<readonly Wish[]>([]);
  let commands = 0;
  let patience: ReturnType<typeof setTimeout> | undefined;

  const keep = (isKept: (wish: Wish) => boolean): void => {
    const kept = wishes.peek().filter(isKept);
    if (kept.length < wishes.peek().length) wishes.value = kept;
  };

  const stopWatching = effect(() => {
    const legs = legsOf(trade.value);
    // A state that comes after the answer is right, whatever it says.
    untracked(() => keep((wish) => !wish.isAccepted && isUnseen(wish, legs.get(wish.orderId))));
  });

  const accepted = (command: number): void => {
    const legs = legsOf(trade.peek());
    const isDone = (wish: Wish): boolean => !isUnseen(wish, legs.get(wish.orderId)) || legs.get(wish.orderId)?.price === wish.price;
    keep((wish) => wish.command !== command || !isDone(wish));
    wishes.value = wishes.peek().map((wish) => (wish.command === command ? { ...wish, isAccepted: true } : wish));
    clearTimeout(patience);
    patience = setTimeout(() => keep((wish) => !wish.isAccepted), PATIENCE_MS);
  };
  const refused = (command: number): void => keep((wish) => wish.command !== command);

  return {
    prices: computed(() => new Map(wishes.value.map(({ orderId, price }) => [orderId, price]))),
    add(orderIds, price, sent) {
      const command = ++commands;
      const others = wishes.peek().filter(({ orderId }) => !orderIds.includes(orderId));
      wishes.value = [...others, ...orderIds.map((orderId) => ({ orderId, price, command, isAccepted: false }))];
      sent.then(
        (isAccepted) => (isAccepted ? accepted(command) : refused(command)),
        (error: unknown) => {
          console.error("an order could not be moved", error);
          refused(command);
        },
      );
    },
    dispose() {
      stopWatching();
      clearTimeout(patience);
    },
  };
}

/** The trades as they are going to be: a dropped price counts like one that the broker has been asked for. */
export function withWishes(groups: readonly Group[], prices: ReadonlyMap<number, number>): readonly Group[] {
  if (prices.size === 0) return groups;
  const askedOf = ({ orderId, asked, price }: Leg): number | null => {
    const goal = prices.get(orderId) ?? asked;
    return goal === price ? null : goal;
  };
  return groups.map((group) => ({ ...group, legs: group.legs.map((leg) => ({ ...leg, asked: askedOf(leg) })) }));
}

function legsOf(state: Trade | null): ReadonlyMap<number, Leg> {
  return new Map((state?.groups ?? []).flatMap((group) => group.legs.map((leg) => [leg.orderId, leg] as const)));
}

/** The order lives, and the server does not show the wish yet. */
const isUnseen = (wish: Wish, leg: Leg | undefined): boolean => leg !== undefined && leg.asked !== wish.price;
