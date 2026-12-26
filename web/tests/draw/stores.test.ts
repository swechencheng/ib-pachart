// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { storeFor } from "../../src/draw/stores.ts";
import { type FakeServer, startServer } from "./fake_server.ts";
import { line } from "./samples.ts";

let server: FakeServer;
let openStore: typeof storeFor;

const NOW = { tickSize: 0.25, contractMonth: () => "202703" };

beforeEach(async () => {
  vi.useFakeTimers();
  vi.resetModules();
  sessionStorage.clear();
  server = startServer("202703");
  ({ storeFor: openStore } = await import("../../src/draw/stores.ts"));
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const pass = (ms: number): Promise<unknown> => vi.advanceTimersByTimeAsync(ms);
const leavePage = (): boolean => window.dispatchEvent(new Event("pagehide"));

function showPage(isShown: boolean): void {
  vi.spyOn(document, "hidden", "get").mockReturnValue(!isShown);
  document.dispatchEvent(new Event("visibilitychange"));
}

test("ES and MES share one store, NQ has its own", () => {
  expect(openStore({ family: "ES", ...NOW })).toBe(openStore({ family: "ES", ...NOW }));
  expect(openStore({ family: "NQ", ...NOW })).not.toBe(openStore({ family: "ES", ...NOW }));
});

test("a change goes to its own family after the trader has switched", async () => {
  const es = openStore({ family: "ES", ...NOW });
  es.refresh();
  await pass(0);
  es.book.record([line("one")]);

  const nq = openStore({ family: "NQ", ...NOW });
  nq.refresh();
  await pass(400);

  expect(server.log).toEqual(["GET ES", "GET NQ", "PUT ES"]);
  expect(nq.book.drawings.value).toEqual([]);
});

test("a page that is closed sends the changes of all families", async () => {
  const stores = ["ES", "NQ", "RTY"].map((family) => openStore({ family, ...NOW }));
  for (const store of stores) store.refresh();
  await pass(0);
  server.log.length = 0;
  for (const store of stores.slice(0, 2)) store.book.record([line("one")]);

  leavePage();

  expect(server.log).toEqual(["PUT ES", "PUT NQ"]);
});

test("a page in the background sends its change, because the system may end it there", async () => {
  const store = openStore({ family: "ES", ...NOW });
  store.refresh();
  await pass(0);
  store.book.record([line("one")]);

  showPage(false);
  await pass(0);
  expect(server.log).toEqual(["GET ES", "PUT ES"]);

  showPage(true);
  await pass(1000);
  expect(server.log).toEqual(["GET ES", "PUT ES"]);
});
