// @vitest-environment happy-dom
import { signal } from "@preact/signals";
import type { JSX } from "preact";
import { expect, test, vi } from "vitest";
import { usePress } from "../../src/panel/press.ts";
import { isSteady, watchPlaces } from "../../src/panel/steady.ts";
import { click, openStage, pressEnter, type Stage } from "./stage.ts";

const rows = signal<readonly string[]>([]);
const heading = signal("");
/** How far the rows are from where they would be. */
let offset = 0;
let pressed: string[] = [];

function Row({ name }: { readonly name: string }): JSX.Element {
  const { handlers } = usePress(() => () => Promise.resolve(pressed.push(name)));
  return (
    <button type="button" aria-label={name} {...handlers}>
      {name}
    </button>
  );
}
function Rows(): JSX.Element {
  return (
    <>
      <p>{heading}</p>
      {rows.value.map((name) => (
        <Row key={name} name={name} />
      ))}
    </>
  );
}

/** Rows of 32 px below each other, as a browser would lay them out. */
function openRows(...names: readonly string[]): Stage {
  pressed = [];
  offset = 0;
  rows.value = names;
  heading.value = "short";
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
    return new DOMRect(8, [...(this.parentElement?.children ?? [])].indexOf(this) * 32 + offset, 100, 32);
  });
  const stage = openStage(<Rows />);
  watchPlaces(stage.root);
  return stage;
}

test("a key that has been in its place for a while reacts at once", async () => {
  const stage = openRows("a", "b");
  await stage.pass(300);

  click(stage.key("b"));

  expect(pressed).toEqual(["b"]);
});

test("a key that has slid under the pointer does not react for 300 ms: the press was meant for another one", async () => {
  const stage = openRows("a", "b", "c");
  await stage.pass(1000);

  stage.frame(() => (rows.value = ["b", "c"]));
  await stage.pass(200);
  click(stage.key("b"));
  expect(pressed).toEqual([]);

  await stage.pass(100);
  click(stage.key("b"));
  expect(pressed).toEqual(["b"]);
});

test("a key that did not move is not held up by what happens below it", async () => {
  const stage = openRows("a", "b");
  await stage.pass(1000);

  stage.frame(() => (rows.value = ["a", "c", "b"]));
  click(stage.key("a"));

  expect(pressed).toEqual(["a"]);
});

test("a key that has just appeared does not react yet", async () => {
  const stage = openRows("a");
  await stage.pass(1000);

  stage.frame(() => (rows.value = ["a", "new"]));
  await stage.pass(0); // happy-dom tells of new elements with a timer
  click(stage.key("new"));

  expect(pressed).toEqual([]);
});

test("a longer text above it moves a key as well", async () => {
  const stage = openRows("a");
  await stage.pass(1000);

  stage.frame(() => (heading.value = "so long that it needs a second line"));
  offset = 18;
  await stage.pass(0);
  click(stage.key("a"));

  expect(pressed).toEqual([]);
});

test("a phone that has just been turned has its keys in other places, also while no price changes", async () => {
  const stage = openRows("a");
  await stage.pass(1000);

  offset = 120;
  window.dispatchEvent(new Event("resize"));
  await stage.pass(200);
  click(stage.key("a"));
  expect(pressed).toEqual([]);

  await stage.pass(100);
  click(stage.key("a"));
  expect(pressed).toEqual(["a"]);
});

test("scrolling is the trader's own doing: the key under the pointer reacts at once", async () => {
  const stage = openRows("a", "b");
  await stage.pass(1000);

  offset = -32;
  stage.get("p").dispatchEvent(new Event("scroll")); // the list inside scrolls, and this event does not bubble
  stage.frame(() => (heading.value = "another price"));
  await stage.pass(0);
  click(stage.key("b"));

  expect(pressed).toEqual(["b"]);
});

test("the pixel by which a pressed key goes down is no move", async () => {
  const stage = openRows("a");
  await stage.pass(1000);

  offset = 1;
  stage.frame(() => (heading.value = "another price"));
  await stage.pass(0);
  click(stage.key("a"));

  expect(pressed).toEqual(["a"]);
});

test("the keyboard goes with its key, wherever that moves", async () => {
  const stage = openRows("a", "b");
  await stage.pass(1000);

  stage.frame(() => (rows.value = ["b"]));
  pressEnter(stage.key("b"));

  expect(pressed).toEqual(["b"]);
});

test("nobody looks any more after the end", async () => {
  const stage = openRows("a");
  const root = document.createElement("div");
  const list = document.createElement("div");
  root.append(list);
  const stop = watchPlaces(root);
  stop();

  const key = document.createElement("button");
  list.append(key);
  await stage.pass(0);
  list.dispatchEvent(new Event("scroll"));

  expect(isSteady(key)).toBe(true);
});
