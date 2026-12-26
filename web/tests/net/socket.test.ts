// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { type ServerSocket, openSocket } from "../../src/net/socket.ts";
import { installSockets, setVisible, type SocketRow } from "./fake_socket.ts";

let sockets: SocketRow;
let link: ServerSocket;
let events: string[];

beforeEach(() => {
  vi.useFakeTimers();
  sockets = installSockets();
  events = [];
  link = openSocket("ws://chart/ws", {
    opened: () => events.push("opened"),
    received: (text) => events.push(text),
    lost: () => events.push("lost"),
  });
});

afterEach(() => {
  link.close();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

/** Lets `ms` pass while the server says something every five seconds. */
function talk(ms: number): void {
  for (let passed = 0; passed < ms; passed += 5000) {
    vi.advanceTimersByTime(Math.min(5000, ms - passed));
    sockets.last.say("status");
  }
}

test("a connection opens, tells what it hears and sends", () => {
  expect(sockets.last.url).toBe("ws://chart/ws");
  expect(link.send("too early")).toBe(false);

  sockets.last.accept();
  sockets.last.say("hello");

  expect(events).toEqual(["opened", "hello"]);
  expect(link.send("watch")).toBe(true);
  expect(sockets.last.sent).toEqual(["watch"]);
});

test("waits longer after every failure, but never more than three seconds", () => {
  const waits: number[] = [];

  for (let count = 0; count < 7; count += 1) {
    sockets.last.break();
    const before = sockets.all.length;
    const start = Date.now();
    while (sockets.all.length === before) vi.advanceTimersByTime(10);
    waits.push(Date.now() - start);
  }

  expect(waits).toEqual([250, 500, 1000, 2000, 3000, 3000, 3000]);
  expect(sockets.alive).toHaveLength(1);
});

test("after a connection that has held the first retry comes quickly again", () => {
  sockets.last.break();
  vi.advanceTimersByTime(250);
  sockets.last.break();
  vi.advanceTimersByTime(500);
  sockets.last.accept();
  talk(10_000);

  sockets.last.break();
  vi.advanceTimersByTime(250);

  expect(sockets.all).toHaveLength(4);
  expect(events.filter((event) => event !== "status")).toEqual(["lost", "lost", "opened", "lost"]);
});

test("a server that accepts and hangs up at once is not stormed", () => {
  for (let passed = 0; passed < 60_000; passed += 50) {
    if (sockets.last.readyState === 0) {
      sockets.last.accept();
      sockets.last.break();
    }
    vi.advanceTimersByTime(50);
  }

  expect(sockets.all.length).toBeLessThan(25);
  expect(sockets.all.length).toBeGreaterThan(18);
});

test("twelve seconds without a message end the connection and start a new one at once", () => {
  sockets.last.accept();
  talk(30_000);
  const old = sockets.last;

  vi.advanceTimersByTime(11_000);
  expect(sockets.last).toBe(old);
  vi.advanceTimersByTime(2000);

  expect(old.readyState).toBe(2);
  expect(sockets.all).toHaveLength(2);
  expect(sockets.alive).toEqual([sockets.last]);
  expect(events.at(-1)).toBe("lost");
});

test("an attempt that hangs is given up as well", () => {
  vi.advanceTimersByTime(13_000);

  expect(sockets.all).toHaveLength(2);
  expect(sockets.alive).toHaveLength(1);
});

test("nothing an older connection does counts any more", () => {
  sockets.last.accept();
  const old = sockets.last;
  vi.advanceTimersByTime(13_000);
  sockets.last.accept();
  events.length = 0;

  old.say("late");
  old.accept();
  old.break();
  vi.advanceTimersByTime(3000);

  expect(events).toEqual([]);
  expect(sockets.all).toHaveLength(2);
});

test("back online: a waiting page connects at once and only once", () => {
  for (let count = 0; count < 5; count += 1) {
    sockets.last.break();
    vi.advanceTimersByTime(3000);
  }
  sockets.last.break();
  const before = sockets.all.length;

  window.dispatchEvent(new Event("online"));

  expect(sockets.all).toHaveLength(before + 1);
  sockets.last.accept();
  talk(10_000);
  expect(sockets.all).toHaveLength(before + 1);
});

test("back online counts for a page in the background as well", () => {
  setVisible(false);
  sockets.last.break();

  window.dispatchEvent(new Event("online"));

  expect(sockets.alive).toHaveLength(1);
});

test("the page comes to the front: a talking connection stays, a silent one is replaced at once", () => {
  sockets.last.accept();
  setVisible(false);
  talk(60_000);
  setVisible(true);
  expect(sockets.all).toHaveLength(1);

  vi.advanceTimersByTime(7000);
  setVisible(false);
  expect(sockets.all).toHaveLength(1);
  setVisible(true);

  expect(sockets.all).toHaveLength(2);
  expect(sockets.alive).toHaveLength(1);
  expect(events.at(-1)).toBe("lost");
});

test("sleep is noticed although the timer of the page stood still", () => {
  sockets.last.accept();
  sockets.last.say("status");
  vi.setSystemTime(Date.now() + 3_600_000);

  setVisible(true);

  expect(sockets.all).toHaveLength(2);
});

test("closed is closed: no retry, no events", () => {
  sockets.last.accept();
  const old = sockets.last;
  link.close();

  old.break();
  window.dispatchEvent(new Event("online"));
  setVisible(true);
  vi.advanceTimersByTime(60_000);

  expect(sockets.all).toHaveLength(1);
  expect(events).toEqual(["opened"]);
  expect(link.send("watch")).toBe(false);
});
