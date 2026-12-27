import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { writeDocument } from "../../src/draw/document.ts";
import { loadDocument, saveDocument } from "../../src/draw/requests.ts";
import { type FakeServer, offline, startServer, status } from "./fake_server.ts";
import { line } from "./samples.ts";

const DOCUMENT = writeDocument("202703", [line("one")], 0.25);

let server: FakeServer;

beforeEach(() => {
  vi.useFakeTimers();
  server = startServer();
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

test("what is saved can be loaded again", async () => {
  expect(await saveDocument("ES", DOCUMENT)).toBe("saved");

  expect(await loadDocument("ES", "202703")).toEqual({ raw: { ...DOCUMENT, shift: 0 } });
  expect(server.log).toEqual(["PUT ES", "GET ES"]);
});

test("the drawings are wanted at the prices of the contract on the chart", async () => {
  await loadDocument("ES", "202706");

  expect(server.asked).toBe("202706");
});

test.each([
  [409, "moved"],
  [413, "tooLarge"],
  [400, "refused"],
  [403, "refused"],
  [503, "failed"],
  [502, "failed"],
] as const)("the answer %d to a document means: %s", async (code, result) => {
  server.fail = status(code);

  expect(await saveDocument("ES", DOCUMENT)).toBe(result);
});

test("a server that cannot be reached is a failure, not an error", async () => {
  server.fail = offline;

  expect(await saveDocument("ES", DOCUMENT)).toBe("failed");
  expect(await loadDocument("ES", "202703")).toBeNull();
});

test("an answer that is no JSON or no success is no document", async () => {
  server.fail = () => new Response("<html>sign in</html>");
  expect(await loadDocument("ES", "202703")).toBeNull();

  server.fail = status(503);
  expect(await loadDocument("ES", "202703")).toBeNull();
});

test("a server that does not answer is given up after ten seconds", async () => {
  server.hold();
  const [loading, saving] = [loadDocument("ES", "202703"), saveDocument("ES", DOCUMENT)];

  await vi.advanceTimersByTimeAsync(10_000);

  expect(await loading).toBeNull();
  expect(await saving).toBe("failed");
  expect(vi.getTimerCount()).toBe(0);
});

test("a document outlives the page unless it is too large for that", async () => {
  await saveDocument("ES", DOCUMENT);
  expect(server.isKept).toBe(true);

  const many = Array.from({ length: 600 }, (_, index) => line(`line-${index}`));
  expect(await saveDocument("ES", writeDocument("202703", many, 0.25))).toBe("saved");
  expect(server.isKept).toBe(false);
});
