// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { isGreeted, isMisfit } from "../../src/net/line.ts";
import { connection, hello, market, status } from "../../src/state.ts";
import { Waiting } from "../../src/ui/waiting.tsx";
import { openPage } from "../fake_page.ts";
import { react, show, type Shown } from "./render.ts";

let page: Shown;

beforeEach(() => {
  vi.useFakeTimers();
  openPage();
  hello.value = null;
  market.value = null;
  connection.value = "opening";
  isGreeted.value = false;
  isMisfit.value = false;
  page = show(<Waiting />);
});

afterEach(() => {
  page.remove();
  vi.useRealTimers();
});

const pass = (ms: number): void => react(() => void vi.advanceTimersByTime(ms));

test("a page that starts as usual says nothing about it", () => {
  pass(900);

  expect(page.root.textContent).toBe("");
});

test("a server that does not answer: the page says what it is waiting for", () => {
  pass(1000);

  expect(page.text(".waiting")).toBe("ConnectingThe server has not answered yet. The page keeps trying.");
});

test("the server is there, but has no chart: the page says why", () => {
  react(() => {
    connection.value = "lost";
    isGreeted.value = true;
    status.value = { t: "status", feed: "down", reason: "no gateway on port 4001", markets: {} };
  });
  pass(1000);

  expect(page.text(".waiting")).toBe("Gateway not connectedNo gateway on port 4001.");
});

test("a page of another version says so in full", () => {
  react(() => (isMisfit.value = true));
  pass(1000);

  expect(page.text(".waiting")).toContain("Build the page, restart the server and load this page again.");
});

test("the words go when the first chart comes, and do not come back when the connection breaks", () => {
  pass(1000);

  react(() => {
    openPage();
    isGreeted.value = true;
  });
  expect(page.root.textContent).toBe("");

  react(() => {
    connection.value = "lost";
    isGreeted.value = false;
  });
  pass(5000);
  expect(page.root.textContent).toBe("");
});
