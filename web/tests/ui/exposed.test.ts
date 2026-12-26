// @vitest-environment happy-dom
import { afterEach, expect, test, vi } from "vitest";
import { live } from "../../src/data/live.ts";
import * as state from "../../src/state.ts";
import { exposeToTests } from "../../src/ui/exposed.ts";
import { hello } from "../net/server_says.ts";

let stop = (): void => {};
const exposed = (): unknown => Reflect.get(window, "__pachart");

afterEach(() => {
  stop();
  state.hello.value = null;
  vi.unstubAllGlobals();
});

test("browser tests can look into a page that shows a simulation", () => {
  stop = exposeToTests();
  expect(exposed()).toBeUndefined();

  state.hello.value = hello({ isSimulated: true });

  expect(exposed()).toEqual({ live, state });
});

test("a page with real prices shows nobody its inside", () => {
  stop = exposeToTests();

  state.hello.value = hello({ isSimulated: false });

  expect(exposed()).toBeUndefined();
});

test("a server that changes from simulation to real prices closes the door again", () => {
  stop = exposeToTests();
  state.hello.value = hello({ isSimulated: true });

  state.hello.value = hello({ isSimulated: false });

  expect(exposed()).toBeUndefined();
});

test("on the development server the inside is open until the server says that the prices are real", () => {
  stop = exposeToTests("dev");
  expect(exposed()).toEqual({ live, state });

  state.hello.value = hello({ isSimulated: false });

  expect(exposed()).toBeUndefined();
});
