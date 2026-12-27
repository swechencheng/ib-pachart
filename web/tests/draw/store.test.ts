// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { writeDocument } from "../../src/draw/document.ts";
import type { Drawing } from "../../src/draw/drawing.ts";
import { createStore, type Store } from "../../src/draw/store.ts";
import { toasts } from "../../src/state.ts";
import { answerQuestion } from "../fake_page.ts";
import { type FakeServer, offline, startServer, status } from "./fake_server.ts";
import { line } from "./samples.ts";

const TICK = 0.25;

let server: FakeServer;

beforeEach(() => {
  vi.useFakeTimers();
  server = startServer("202703");
  sessionStorage.clear();
  toasts.value = [];
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const pass = (ms: number): Promise<unknown> => vi.advanceTimersByTimeAsync(ms);
const newStore = (): Store => createStore({ family: "ES", tickSize: TICK, contractMonth: () => "202703" });
const put = (month: string, ...drawings: readonly Drawing[]): void => {
  server.saved.set("ES", writeDocument(month, drawings, TICK));
};
const saved = (): unknown => server.saved.get("ES");
const documentOf = (month: string, ...drawings: readonly Drawing[]): unknown => writeDocument(month, drawings, TICK);
const said = (): readonly string[] => toasts.value.map(({ level, text }) => `${level}: ${text}`);

/** Its page goes away: nothing of it runs any more. */
async function close(store: Store): Promise<void> {
  store.leave();
  await pass(0);
  vi.clearAllTimers();
}

/** A store that has loaded what the server has. */
async function loaded(): Promise<Store> {
  const store = newStore();
  store.refresh();
  await pass(0);
  server.log.length = 0;
  return store;
}

const add = (store: Store, ...drawings: readonly Drawing[]): void =>
  store.book.record([...store.book.drawings.peek(), ...drawings]);

test("the drawings come from the server, and loading is nothing to save", async () => {
  put("202703", line("one"), line("two"));
  const store = await loaded();

  await pass(60_000);

  expect(store.book.drawings.value).toEqual([line("one"), line("two")]);
  expect(store.book.undo()).toBe(false);
  expect(server.log).toEqual([]);
});

test("a change is saved 400 milliseconds after the last one", async () => {
  const store = await loaded();

  add(store, line("one"));
  await pass(300);
  add(store, line("two"));
  await pass(399);
  expect(server.log).toEqual([]);

  await pass(1);
  expect(server.log).toEqual(["PUT ES"]);
  expect(saved()).toEqual(documentOf("202703", line("one"), line("two")));
  await pass(60_000);
  expect(server.log).toHaveLength(1);
});

test("a change that is taken back in time is not sent at all", async () => {
  const store = await loaded();

  add(store, line("one"));
  store.book.undo();
  await pass(1000);

  expect(server.log).toEqual([]);
});

test("one request at a time, and the newest state wins", async () => {
  const store = await loaded();
  add(store, line("one"));
  server.hold();
  await pass(400);

  add(store, line("two"));
  await pass(3000);
  add(store, line("three"));
  await pass(3000);
  expect(server.log).toEqual(["PUT ES"]);

  server.release();
  await pass(400);
  expect(server.log).toEqual(["PUT ES", "PUT ES"]);
  expect(saved()).toEqual(documentOf("202703", line("one"), line("two"), line("three")));
});

test("after a failure it tries again with growing pauses", async () => {
  const store = await loaded();
  server.fail = offline;
  add(store, line("one"));
  await pass(400);

  const tries: number[] = [];
  for (let second = 1; second <= 91; second += 1) {
    const before = server.log.length;
    await pass(1000);
    if (server.log.length > before) tries.push(second);
  }

  expect(tries).toEqual([1, 3, 7, 15, 31, 61, 91]);
  expect(store.book.drawings.value).toEqual([line("one")]);
});

test("the warning comes once, and a word when it works again", async () => {
  const store = await loaded();
  const levels: string[] = [];
  toasts.subscribe((all) => void (all.at(-1) !== undefined && levels.push(all.at(-1)?.text ?? "")));
  server.fail = status(503);
  add(store, line("one"));
  await pass(29_000);
  expect(levels).toEqual([]);

  await pass(3000);
  expect(said()).toEqual([expect.stringMatching(/^warn: .*not saved/)]);
  await pass(60_000);
  expect(new Set(levels).size).toBe(1);

  server.fail = null;
  await pass(30_000);
  expect(said()).toEqual([expect.stringMatching(/^good: .*again/)]);
  expect(saved()).toEqual(documentOf("202703", line("one")));
});

test("a short failure is not worth a word", async () => {
  const store = await loaded();
  server.fail = offline;
  add(store, line("one"));
  await pass(5000);
  server.fail = null;
  await pass(5000);

  expect(saved()).toEqual(documentOf("202703", line("one")));
  expect(said()).toEqual([]);
});

test("what is taken back while the answer to its save gets lost does not come back", async () => {
  const store = await loaded();
  server.fail = () => {
    put("202703", line("one")); // it has arrived
    return offline();
  };
  add(store, line("one"));
  await pass(400);
  server.fail = null;

  store.book.undo();
  await pass(3000);
  store.refresh();
  await pass(1000);

  expect(store.book.drawings.value).toEqual([]);
  expect(saved()).toEqual(documentOf("202703"));
});

test("a new change does not wait for the end of a long pause", async () => {
  const store = await loaded();
  server.fail = offline;
  add(store, line("one"));
  await pass(20_000);
  server.fail = null;

  add(store, line("two"));
  await pass(400);

  expect(saved()).toEqual(documentOf("202703", line("one"), line("two")));
});

test("what is drawn before the server has answered is added to what it has", async () => {
  put("202703", line("old"));
  server.fail = offline;
  const store = newStore();
  store.refresh();
  add(store, line("new"));
  await pass(2000);
  expect(server.log.every((entry) => entry.startsWith("GET"))).toBe(true);

  server.fail = null;
  await pass(3000);

  expect(store.book.drawings.value).toEqual([line("old"), line("new")]);
  expect(saved()).toEqual(documentOf("202703", line("old"), line("new")));
  store.book.undo();
  expect(store.book.drawings.value).toEqual([line("old")]);
});

test("drawings that cannot be loaded for half a minute are worth a warning", async () => {
  server.fail = status(502);
  newStore().refresh();

  await pass(32_000);

  expect(said()).toEqual([expect.stringMatching(/^warn: .*loaded/)]);
});

test("drawings of an earlier contract are shifted and saved for the new one", async () => {
  put("202612", line("one", 27_640));
  server.spreads.set("202612", 220);
  const store = await loaded();
  expect(store.book.drawings.value).toEqual([line("one", 27_860)]);

  await pass(400);

  expect(saved()).toEqual(documentOf("202703", line("one", 27_860)));
  await pass(60_000);
  expect(server.log).toEqual(["PUT ES"]);
});

test("a server that is still loading old bars is asked again until it knows the shift", async () => {
  put("202612", line("one", 27_640));
  const store = await loaded();
  await pass(500);
  expect(store.book.drawings.value).toEqual([]);

  server.spreads.set("202612", 220);
  await pass(1000);

  expect(store.book.drawings.value).toEqual([line("one", 27_860)]);
  expect(said()).toEqual([]);
});

test("a page that was open over the restart waits for the shift as well, and saves nothing before", async () => {
  server.month = "202612";
  put("202612", line("one", 27_640));
  const store = await loaded();

  server.month = "202703";
  store.refresh();
  add(store, line("two", 27_600));
  await pass(500);
  expect(server.log).toEqual(["GET ES"]);
  server.spreads.set("202612", 220);
  await pass(3000);

  expect(store.book.drawings.value).toEqual([line("one", 27_860), line("two", 27_820)]);
  expect(saved()).toEqual(documentOf("202703", line("one", 27_860), line("two", 27_820)));
  expect(said()).toEqual([]);
});

test("without a known shift they stay where they are, which is said once and saved only with a change", async () => {
  put("202612", line("one", 27_640));
  const store = await loaded();
  await pass(92_000); // a minute and a half, because the server could still get to know it
  expect(store.book.drawings.value).toEqual([line("one", 27_640)]);
  expect(said().filter((text) => /old prices/.test(text))).toHaveLength(1);
  expect(server.log).not.toContain("PUT ES");

  toasts.value = [];
  store.refresh();
  await pass(3000);
  expect(said()).toEqual([]);

  add(store, line("two"));
  await pass(400);
  expect(saved()).toEqual(documentOf("202703", line("one", 27_640), line("two")));
});

test("an empty document of an earlier contract has no prices, so there is nothing to wait for and nothing to say", async () => {
  put("202612");
  const store = await loaded();

  add(store, line("one"));
  await pass(400);
  expect(saved()).toEqual(documentOf("202703", line("one")));

  await pass(92_000);
  expect(said()).toEqual([]);
});

test("a page without a single drawing stays silent after such a roll", async () => {
  put("202612");
  await loaded();

  await pass(92_000);

  expect(said()).toEqual([]);
});

test("a roll in the middle of a change moves everything, also what can be taken back", async () => {
  put("202612", line("one", 27_640));
  server.month = "202612";
  const store = await loaded();
  add(store, line("two", 27_600));

  server.month = "202703";
  server.spreads.set("202612", 220);
  await pass(2000);

  expect(server.log).toEqual(["PUT ES", "GET ES", "PUT ES"]);
  expect(store.book.drawings.value).toEqual([line("one", 27_860), line("two", 27_820)]);
  expect(saved()).toEqual(documentOf("202703", line("one", 27_860), line("two", 27_820)));
  store.book.undo();
  expect(store.book.drawings.value).toEqual([line("one", 27_860)]);
});

test("a roll without a change in the way keeps the steps too", async () => {
  server.month = "202612";
  const store = await loaded();
  add(store, line("one", 27_640));
  add(store, line("two", 27_600));
  await pass(400);

  server.month = "202703";
  server.spreads.set("202612", -40);
  store.refresh();
  await pass(1000);

  expect(saved()).toEqual(documentOf("202703", line("one", 27_600), line("two", 27_560)));
  store.book.undo();
  expect(store.book.drawings.value).toEqual([line("one", 27_600)]);
});

test("when another page has moved the drawings over the roll already, its version counts", async () => {
  server.month = "202612";
  put("202612", line("one", 27_640));
  const store = await loaded();
  add(store, line("two", 27_600));

  server.month = "202703";
  put("202703", line("one", 27_860));
  await pass(2000);

  expect(store.book.drawings.value).toEqual([line("one", 27_860)]);
  expect(said()).toEqual([expect.stringMatching(/^warn: .*rolled/)]);
  expect(saved()).toEqual(documentOf("202703", line("one", 27_860)));
});

test("when another page has moved the empty document already, what was deleted does not come back at its old prices", async () => {
  server.month = "202612";
  put("202612", line("one", 27_640));
  const store = await loaded();
  store.book.record([]);
  await pass(400);

  server.month = "202703";
  put("202703");
  store.refresh();
  await pass(1000);

  expect(store.book.undo()).toBe(false);
});

test("a roll before the very first save leaves the drawings at their old prices, and the trader is told", async () => {
  server.month = "202612";
  const store = await loaded();
  add(store, line("one", 27_640));

  server.month = "202703";
  await pass(2000);

  expect(saved()).toEqual(documentOf("202703", line("one", 27_640)));
  expect(said()).toEqual([expect.stringMatching(/^warn: .*rolled/)]);
});

test("while one index waits with its roll, each chart has the drawings at its own prices", async () => {
  const { store, show } = await besideAWaitingRoll();
  expect(store.book.drawings.value).toEqual([line("one", 27_640)]);

  show("202706");
  await pass(1000);
  expect(store.book.drawings.value).toEqual([line("one", 27_890)]);

  show("202703");
  await pass(1000);
  expect(store.book.drawings.value).toEqual([line("one", 27_640)]);
  expect(saved()).toEqual(documentOf("202703", line("one", 27_640)));
});

test("an unsaved change follows the trader to a chart of another month", async () => {
  const { store, show } = await besideAWaitingRoll();
  add(store, line("two", 27_600));

  show("202706");
  await pass(2000);

  expect(store.book.drawings.value).toEqual([line("one", 27_890), line("two", 27_850)]);
  expect(saved()).toEqual(documentOf("202706", line("one", 27_890), line("two", 27_850)));
  expect(said()).toEqual([]);
});

/** ES has rolled, MES waits for an open trade and is on the chart. */
async function besideAWaitingRoll(): Promise<{ readonly store: Store; readonly show: (month: string) => void }> {
  put("202703", line("one", 27_640));
  [server.month, server.waiting] = ["202706", "202703"];
  server.spreads.set("202703", 250);
  let shown = "202703";
  const store = createStore({ family: "ES", tickSize: TICK, contractMonth: () => shown });
  store.refresh();
  await pass(0);
  const show = (month: string): void => {
    shown = month;
    store.refresh();
  };
  return { store, show };
}

test("a server that keeps saying the contract has changed is not asked without a pause", async () => {
  const store = await loaded();
  const refuse = status(409);
  server.fail = () =>
    server.log.at(-1) === "PUT ES" ? refuse() : Response.json({ version: 1, month: "202703", shift: 0, drawings: [] });
  add(store, line("one"));

  await pass(60_000);

  expect(server.log.length).toBeLessThan(16);
});

test("asking again brings what another page has saved meanwhile", async () => {
  put("202703", line("one"));
  const store = await loaded();
  put("202703", line("one"), line("other"));

  store.refresh();
  await pass(0);

  expect(store.book.drawings.value).toEqual([line("one"), line("other")]);
});

test("but not while something is unsaved here", async () => {
  const store = await loaded();
  add(store, line("mine"));
  put("202703", line("other"));

  store.refresh();
  await pass(400);

  expect(store.book.drawings.value).toEqual([line("mine")]);
  expect(saved()).toEqual(documentOf("202703", line("mine")));
});

test("a document that is damaged in parts keeps its good drawings and says once how many are lost", async () => {
  server.saved.set("ES", { version: 1, month: "202703", drawings: [{ kind: "cube" }, ...writeDocument("202703", [line("one")], TICK).drawings, 7] });
  const store = await loaded();

  expect(store.book.drawings.value).toEqual([line("one")]);
  expect(said()).toEqual([expect.stringMatching(/^warn: 2 /)]);

  toasts.value = [];
  store.refresh(); // as whenever the trader comes back to the page
  await pass(0);
  expect(said()).toEqual([]);
});

test("a document that cannot be read is replaced only when the trader wants it", async () => {
  server.fail = () => Response.json({ version: 2, month: "202703", shift: 0, layers: [] });
  const store = await loaded();
  server.fail = null;
  expect(said()).toEqual([expect.stringMatching(/^warn: .*cannot be read/)]);
  await pass(60_000);
  expect(server.log).toEqual([]);

  add(store, line("one"));
  await pass(400);
  expect(server.log).toEqual([]);
  expect(answerQuestion(true)).toMatch(/Replace/);
  await pass(0);

  expect(saved()).toEqual(documentOf("202703", line("one")));
});

test("when he does not want it the new drawings stay on this page, without another question", async () => {
  server.fail = () => Response.json({ version: 2 });
  const store = await loaded();
  server.fail = null;
  add(store, line("one"));
  await pass(400);
  answerQuestion(false);
  await pass(0);

  add(store, line("two"));
  store.leave();
  await pass(5000);

  expect(server.log).toEqual([]);
  expect(store.book.drawings.value).toHaveLength(2);
});

test.each([
  [413, /^bad: .*too many/],
  [400, /^bad: .*not accept/],
])("a document that the server refuses with %d is not sent again until something changes", async (code, text) => {
  const store = await loaded();
  server.fail = status(code);
  add(store, line("one"));
  await pass(1000);
  expect(said()).toEqual([expect.stringMatching(text)]);
  await pass(60_000);
  expect(server.log).toEqual(["PUT ES"]);

  server.fail = null;
  add(store, line("two"));
  await pass(400);
  expect(saved()).toEqual(documentOf("202703", line("one"), line("two")));
});

test("a page that goes away sends its last change at once", async () => {
  const store = await loaded();
  add(store, line("one"));

  store.leave();
  await pass(0);

  expect(saved()).toEqual(documentOf("202703", line("one")));
  expect(server.isKept).toBe(true);
});

test("also when an older state is on its way, but not the same state twice", async () => {
  const store = await loaded();
  add(store, line("one"));
  server.hold();
  await pass(400);
  store.leave();
  expect(server.log).toEqual(["PUT ES"]);

  add(store, line("two"));
  store.leave();
  expect(server.log).toEqual(["PUT ES", "PUT ES"]);

  server.release();
  await pass(0);
  expect(saved()).toEqual(documentOf("202703", line("one"), line("two")));
});

test("after a refresh the trader can take back what he did before it", async () => {
  const before = await loaded();
  add(before, line("one"));
  add(before, line("two"));
  before.leave();
  await pass(0);

  const after = await loaded();
  expect(after.book.drawings.value).toEqual([line("one"), line("two")]);
  after.book.undo();
  await pass(400);

  expect(saved()).toEqual(documentOf("202703", line("one")));
});

test("a last change that did not reach the server is there after a refresh, and is saved then", async () => {
  const before = await loaded();
  add(before, line("one"));
  await pass(400);
  server.fail = offline;
  add(before, line("two"));
  await close(before);
  server.fail = null;

  const after = await loaded();
  expect(after.book.drawings.value).toEqual([line("one"), line("two")]);
  await pass(400);

  expect(saved()).toEqual(documentOf("202703", line("one"), line("two")));
});

test("but not when another page has saved something meanwhile", async () => {
  const before = await loaded();
  server.fail = offline;
  add(before, line("mine"));
  await close(before);
  server.fail = null;
  put("202703", line("other"));

  const after = await loaded();
  await pass(1000);

  expect(after.book.drawings.value).toEqual([line("other")]);
  expect(saved()).toEqual(documentOf("202703", line("other")));
});

test("a page that was only in the background keeps nothing for a refresh", async () => {
  const store = await loaded();
  add(store, line("one"));
  store.leave();
  expect(sessionStorage.length).toBe(1);

  store.refresh();

  expect(sessionStorage.length).toBe(0);
});
