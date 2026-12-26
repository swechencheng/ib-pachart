// @vitest-environment happy-dom
import { beforeEach, expect, test, vi } from "vitest";

type Looks = typeof import("../../src/draw/looks.ts");

/** As after a refresh of the page. */
async function load(): Promise<Looks> {
  vi.resetModules();
  return import("../../src/draw/looks.ts");
}

beforeEach(() => localStorage.clear());

test("lines begin white, areas and levels in a colour that leaves the candles in front", async () => {
  const { lookFor } = await load();

  expect(lookFor("trend-line")).toMatchObject({ color: "white", isDashed: false });
  expect(lookFor("rectangle").color).toBe("grey");
  expect(lookFor("fib-retracement").color).toBe("lemon");
});

test("what the trader chose for a kind holds for the next one of that kind, not for others", async () => {
  const { lookFor, rememberLook } = await load();

  rememberLook("ray", { color: "pink", width: 3, isDashed: true });

  expect(lookFor("ray")).toEqual({ color: "pink", width: 3, isDashed: true });
  expect(lookFor("trend-line").color).toBe("white");
});

test("the choice outlives a refresh", async () => {
  (await load()).rememberLook("arrow", { color: "lime", width: 2, isDashed: false });

  expect((await load()).lookFor("arrow")).toEqual({ color: "lime", width: 2, isDashed: false });
});

test("damaged choices count as missing", async () => {
  localStorage.setItem("pachart.drawing-looks", JSON.stringify({ ray: { color: "cyan", width: 9 }, arrow: 7, brush: {} }));
  const { lookFor } = await load();

  expect(lookFor("ray")).toEqual({ color: "white", width: 1, isDashed: false });
  expect(lookFor("arrow").color).toBe("white");
});

test("a text that is no object is no choice either", async () => {
  localStorage.setItem("pachart.drawing-looks", "[1]");

  expect((await load()).lookFor("rectangle").color).toBe("grey");
});
