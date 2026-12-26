// @vitest-environment happy-dom
import { afterEach, expect, test, vi } from "vitest";
import { layout } from "../../src/state.ts";
import { followWindow, layoutFor } from "../../src/ui/layout.ts";

const mouse = (width: number, height = 900) => ({ width, height, isTouch: false });
const touch = (width: number, height: number) => ({ width, height, isTouch: true });

afterEach(() => vi.unstubAllGlobals());

test.each([
  [mouse(2560), "wide"],
  [mouse(1024), "wide"],
  [mouse(1023), "middle"],
  [mouse(768), "middle"],
  [mouse(767), "phone"],
])("the width decides: %o is %s", (screen, name) => {
  expect(layoutFor(screen)).toBe(name);
});

test("a phone stays a phone when it is held sideways, a tablet and a low window do not become one", () => {
  expect(layoutFor(touch(915, 412))).toBe("phone");
  expect(layoutFor(touch(1180, 820))).toBe("wide");
  expect(layoutFor(touch(820, 1180))).toBe("middle");
  expect(layoutFor(mouse(1400, 420))).toBe("wide");
});

/** The browser window gets this size. */
function resize(width: number, height: number, isTouch = false): void {
  vi.stubGlobal("innerWidth", width);
  vi.stubGlobal("innerHeight", height);
  vi.stubGlobal("matchMedia", (query: string) => ({ matches: isTouch && query === "(pointer: coarse)" }));
  window.dispatchEvent(new Event("resize"));
}

test("the page follows its window until it is told to stop", () => {
  resize(1512, 860);
  const stop = followWindow();
  expect(layout.value).toBe("wide");

  resize(900, 860);
  expect(layout.value).toBe("middle");

  resize(860, 400, true);
  expect(layout.value).toBe("phone");

  stop();
  resize(1512, 860);
  expect(layout.value).toBe("phone");
});
