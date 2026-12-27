// @vitest-environment happy-dom
/**
 * Nothing may leave the page but what the trader has let go of, at the price he saw; the chart always shows where the
 * orders are and where they are going; and once everything has come to rest it shows what a fresh one would. Every seed is
 * a story, and a failure tells how it went.
 */

import { afterEach, expect, test } from "vitest";
import type { Row } from "../../src/orders/rows.ts";
import { createScene } from "../../src/orders/scene.ts";
import type { Leg } from "../../src/protocol.ts";
import * as state from "../../src/state.ts";
import { answerQuestion } from "../fake_page.ts";
import { answer, begin, changeLegs, goalOf, inHandOf, livingOf, SERVER, showContract, type Story, TRADER } from "./story.ts";
import { answered } from "./view.ts";

const STORIES = Number(process.env["STORIES"] ?? 40);
const FROM = Number(process.env["FROM"] ?? 1);
const STEPS = 80;

afterEach(() => void (state.question.value = null));

const ordersOf = ({ view }: Story): readonly Row[] => view.scene.rows.value.filter(({ kind }) => kind === "order");
const isInHand = ({ state: now }: Row): boolean => now === "hand" || now === "wrong";
const strokesOf = (rows: readonly Row[], label: string): readonly number[] =>
  [...new Set(rows.flatMap(({ strokes }) => strokes.filter((stroke) => stroke.label === label).map(({ price }) => price)))].toSorted();
const sorted = (prices: readonly (number | null)[]): readonly number[] => [...new Set(prices.flatMap((price) => price ?? []))].toSorted();

function checkCommands(story: Story, before: number): void {
  const news = story.sent.slice(before);
  if (news.length === 0 && state.question.value !== null) return;
  expect(news, "what is sent").toEqual(story.due === null ? [] : [story.due]);
  story.due = null;
}

function checkRows(story: Story): void {
  const { view, hold } = story;
  const [rows, keys] = [ordersOf(story), view.keys()];
  expect(keys, "no key twice").toEqual([...new Set(keys)]);
  const held = inHandOf(story);
  const contracts = held.reduce((sum, { quantity }) => sum + quantity, 0);
  expect(rows.filter(isInHand).map(({ key, price, name }) => [key, price, Number(name.split(" ").at(-1))]), "in the hand").toEqual(
    hold === null ? [] : [[hold.key, hold.price, contracts]],
  );
  expect(strokesOf(rows, "full"), "where the orders are").toEqual(sorted(livingOf(story).map(({ price }) => price)));
  const isHeld = ({ orderId }: Leg): boolean => held.some(({ orderIds }) => orderIds.includes(orderId));
  const goals = livingOf(story).map((item) => (isHeld(item) || goalOf(story, item) === item.price ? null : goalOf(story, item)));
  expect(strokesOf(rows.filter((row) => !isInHand(row)), "hollow"), "where they are going").toEqual(sorted(goals));
}

/** The pointer gives back what has fallen out of the hand. */
function letGoOfLost(story: Story): void {
  const { hold, view } = story;
  if (hold === null) return;
  const isLost = !view.scene.rows.value.some(({ key, grip }) => key === hold.key && grip !== null);
  expect(isLost, "whether it has fallen out of the hand").toBe(inHandOf(story).length === 0);
  if (!isLost) return;
  hold.grip.cancel();
  story.hold = null;
}

async function comeToRest(story: Story): Promise<void> {
  TRADER["presses Escape"]?.(story);
  if (state.question.value !== null) answerQuestion(false);
  await answered();
  while (story.waiting.length > 0) await answer(story, true);
  showContract();
  changeLegs(story, (item) => ({ ...item, price: item.asked ?? item.price, asked: null }));
}

const told = ({ amount, keys, grip, ...row }: Row): unknown => ({
  ...row,
  amount: typeof amount === "string" ? amount : amount.value,
  keys: keys.map(({ text, title, obstacle }) => [text, title, obstacle]),
  isMovable: grip !== null,
});

test.each(Array.from({ length: STORIES }, (_, index) => FROM + index))("story %i", async (seed) => {
  const story = begin(seed);
  const acts = [...Object.entries(SERVER), ...Object.entries(TRADER), ...Object.entries(TRADER)];
  const log: string[] = [];
  try {
    for (let step = 0; step < STEPS; step += 1) {
      const [name, act] = acts[story.dice(0, acts.length - 1)] ?? ["", () => undefined];
      const before = story.sent.length;
      log.push(name);
      await act(story);
      letGoOfLost(story);
      checkCommands(story, before);
      checkRows(story);
    }
    log.push("comes to rest");
    await comeToRest(story);
    const fresh = createScene();
    expect(story.view.scene.rows.value.map(told)).toEqual(fresh.rows.value.map(told));
    fresh.dispose();
  } catch (error) {
    throw new Error(`${log.slice(-12).join(" > ")}\n${error instanceof Error ? error.message : String(error)}`, { cause: error });
  } finally {
    story.view.scene.dispose();
  }
});
