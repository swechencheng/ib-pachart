// @vitest-environment happy-dom
/** The file that the browser loads first, and what lies beside it. The server forbids scripts and styles inside of it. */

import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect, test } from "vitest";

const web = resolve(import.meta.dirname, "../..");
const html = readFileSync(resolve(web, "index.html"), "utf8");
const page = new DOMParser().parseFromString(html, "text/html");

/** What pachart/server/webbuild.py hands out beside the page. */
const SERVED = /^\/[A-Za-z0-9_-][A-Za-z0-9._-]*\.(svg|png|ico|webmanifest)$/;
/** Where a PNG file says how large the picture is. */
const PNG_WIDTH = 16;
const PNG_HEIGHT = 20;

interface Icon {
  readonly src: string;
  readonly sizes: string;
  readonly type: string;
}

const inPublic = (path: string): string => resolve(web, "public", path.slice(1));
const hrefOf = (rel: string): string => page.querySelector(`link[rel="${rel}"]`)?.getAttribute("href") ?? "";
const manifest = (): { icons: readonly Icon[]; start_url: string } =>
  JSON.parse(readFileSync(inPublic(hrefOf("manifest")), "utf8"));

function sizeOf(path: string): string {
  const picture = readFileSync(inPublic(path));
  return `${picture.readUInt32BE(PNG_WIDTH)}x${picture.readUInt32BE(PNG_HEIGHT)}`;
}

test("there is no script and no style inside of the page", () => {
  const elements = [...page.querySelectorAll("*")];

  expect(page.querySelectorAll("style, script:not([src])")).toHaveLength(0);
  expect(elements.flatMap((element) => element.getAttributeNames()).filter((name) => /^(on|style)/.test(name))).toEqual([]);
});

test("everything comes from our own server", () => {
  const named = [...page.querySelectorAll("[src], [href]")].map((item) => item.getAttribute("src") ?? item.getAttribute("href"));

  expect(named.length).toBeGreaterThan(0);
  expect(named.filter((address) => !address?.startsWith("/") || address.startsWith("//"))).toEqual([]);
});

test("the files beside the page exist, and the server hands them out", () => {
  const files = [...[...page.querySelectorAll("link")].map((link) => link.getAttribute("href") ?? ""), ...manifest().icons.map(({ src }) => src)];

  expect(files.filter((file) => !SERVED.test(file) || !existsSync(inPublic(file)))).toEqual([]);
});

test("the pictures have the size that the manifest promises", () => {
  const pictures = manifest().icons.filter(({ type }) => type === "image/png");

  expect(pictures.length).toBeGreaterThan(0);
  for (const { src, sizes } of pictures) expect(sizeOf(src)).toBe(sizes);
  expect(sizeOf(hrefOf("apple-touch-icon"))).toBe("180x180");
});

test("on a phone the page fills the screen and does not zoom", () => {
  const viewport = page.querySelector('meta[name="viewport"]')?.getAttribute("content");

  expect(viewport).toContain("viewport-fit=cover");
  expect(viewport).toContain("user-scalable=no");
});

test("no browser translates the page: it would send the texts away, and the prices would stand still in its own copies of them", () => {
  expect(page.documentElement.getAttribute("translate")).toBe("no");
  expect(page.querySelector('meta[name="google"]')?.getAttribute("content")).toBe("notranslate");
});

test("without JavaScript the page says so", () => {
  expect(page.querySelector("noscript")?.textContent).toContain("JavaScript");
});
