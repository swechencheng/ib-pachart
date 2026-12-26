// @vitest-environment happy-dom
import { signal } from "@preact/signals";
import type { JSX } from "preact";
import { expect, test } from "vitest";
import { useFresh } from "../../src/panel/fresh.ts";
import { openStage } from "./stage.ts";

const meaning = signal("Buy");
const isThere = signal(false);

function Key(): JSX.Element {
  return <b data-fresh={useFresh(meaning)} />;
}
const Place = (): JSX.Element | null => (isThere.value ? <Key /> : null);

test("a key that appears has no new meaning yet; it has one for 300 ms after each change", async () => {
  isThere.value = false;
  const stage = openStage(<Place />);
  const isFresh = (): string | undefined => stage.get("b").dataset["fresh"];

  stage.frame(() => (isThere.value = true));
  expect(isFresh()).toBe("false");

  stage.frame(() => (meaning.value = "Exit"));
  await stage.pass(200);
  stage.frame(() => (meaning.value = "Add"));
  await stage.pass(200);
  expect(isFresh()).toBe("true");

  await stage.pass(100);
  expect(isFresh()).toBe("false");
});
