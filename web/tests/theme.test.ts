import { readFileSync } from "node:fs";
import { expect, test } from "vitest";
import { theme } from "../src/theme.ts";

const css = readFileSync(new URL("../src/styles/tokens.css", import.meta.url), "utf8");

const cssName = (name: string): string =>
  name.replace(/([a-z])([A-Z])/g, "$1-$2").replace(/^(ema)(\d)/, "$1-$2").toLowerCase();

test.each(Object.entries(theme))("the canvas and the style sheet agree on %s", (name, colour) => {
  const match = new RegExp(`--${cssName(name)}:\\s*(#[0-9a-f]{6});`).exec(css);

  expect(match?.[1]).toBe(colour);
});
