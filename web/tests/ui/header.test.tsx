// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { isGreeted, isMisfit } from "../../src/net/line.ts";
import type { Hello, Trade } from "../../src/protocol.ts";
import { hours, shownLevels, watchedSymbol } from "../../src/settings.ts";
import { hello, market, question, status, trade } from "../../src/state.ts";
import { Header } from "../../src/ui/header.tsx";
import { answerQuestion, EMPTY_TRADE, type FakeServer, MES, openPage } from "../fake_page.ts";
import { react, show, type Shown } from "./render.ts";

const SYMBOLS = ["MES", "ES", "MNQ", "NQ"];
let server: FakeServer;
let page: Shown;

beforeEach(() => {
  server = openPage();
  isGreeted.value = true;
  isMisfit.value = false;
  watchedSymbol.value = null;
  status.value = { t: "status", feed: "ready", reason: "", markets: {} };
  greeted({ instruments: SYMBOLS.map((symbol) => ({ ...MES, symbol, name: `Name of ${symbol}` })), isSimulated: false });
  page = show(<Header />);
});

afterEach(() => {
  page.remove();
  vi.useRealTimers();
  hours.value = "all";
  shownLevels.value = Object.fromEntries(Object.keys(shownLevels.value).map((name) => [name, true])) as never;
});

function greeted(change: Partial<Hello>): void {
  if (hello.value !== null) hello.value = { ...hello.value, ...change };
}
function desk(change: Partial<Trade>): void {
  trade.value = { ...EMPTY_TRADE, ...change };
}
/** The key with this name, as a screen reader says it. */
function key(name: string): HTMLButtonElement {
  const found = [...page.root.querySelectorAll("button")].find((button) => nameOf(button) === name);
  if (found === undefined) throw new Error(`no key "${name}"`);
  return found;
}
const nameOf = (button: HTMLElement): string => button.getAttribute("aria-label") ?? button.textContent ?? "";
const press = (name: string): void => react(() => key(name).click());
const isPressed = (name: string): boolean => key(name).getAttribute("aria-pressed") === "true";

// --- symbols ---

test("the symbols stand in the order of the server, the one on the chart is pressed", () => {
  const keys = page.all(".symbols > button");

  expect(keys.map((item) => item.textContent)).toEqual(SYMBOLS);
  expect(keys.map((item) => item.title)).toContain("Name of MNQ");
  expect(SYMBOLS.filter(isPressed)).toEqual(["MES"]);
});

test("another symbol is asked for; its key is pressed when the chart has changed, for that is what is traded", () => {
  press("NQ");
  expect(server.calls).toEqual(["watch NQ"]);

  react(() => (watchedSymbol.value = "NQ"));
  expect(SYMBOLS.filter(isPressed)).toEqual(["MES"]);
  expect(key("NQ").dataset["coming"]).toBe("true");

  react(() => {
    if (market.value !== null) market.value = { ...market.value, symbol: "NQ" };
  });
  expect(SYMBOLS.filter(isPressed)).toEqual(["NQ"]);
  expect(key("NQ").dataset["coming"]).toBe("false");
});

// --- levels and hours ---

test("each level has a switch with the dash of its line, a name of its own, and switches only itself", () => {
  const lines = page.all(".level").map((item) => [nameOf(item), item.dataset["line"]]);
  expect(lines).toEqual([
    ["Yesterday's high", "solid"],
    ["Yesterday's low", "solid"],
    ["Yesterday's close", "dashed"],
    ["Today's high", "solid"],
    ["Today's low", "solid"],
    ["Today's open", "dotted"],
  ]);

  press("Yesterday's close");

  expect(isPressed("Yesterday's close")).toBe(false);
  expect(Object.entries(shownLevels.value).filter(([, isShown]) => !isShown)).toEqual([["yesterdayClose", false]]);

  press("Yesterday's close");
  expect(Object.values(shownLevels.value)).not.toContain(false);
});

test("all hours or the regular ones", () => {
  expect(isPressed("All hours")).toBe(true);

  press("Regular hours");

  expect(hours.value).toBe("regular");
  expect(isPressed("All hours")).toBe(false);
  expect(isPressed("Regular hours")).toBe(true);
});

// --- the link ---

/** What can be read where there is enough room. */
const wide = (selector: string): string => page.text(`${selector} .long`);

test("the state of the link in words, the reason on demand", () => {
  expect(wide(".link")).toBe("Live");

  react(() => (status.value = { t: "status", feed: "down", reason: "no gateway on port 4001", markets: {} }));

  expect(wide(".link")).toBe("Gateway not connected");
  expect(page.text(".link .short")).toBe("No gateway");
  expect(page.get(".link").dataset["state"]).toBe("down");
  expect(page.get(".link").title).toBe("Gateway not connected. No gateway on port 4001.");
  expect(page.get(".link").getAttribute("role")).toBe("status");
});

// --- the account ---

test("to the real account only through the dialog, back to paper at once", async () => {
  press("Paper account");
  expect(server.calls).toEqual([]);
  expect(question.value?.isHeld).toBe(true);
  answerQuestion(true);
  await Promise.resolve();
  expect(server.calls).toEqual(["account real true"]);

  react(() => desk({ account: "real" }));
  press("Real account");
  expect(server.calls).toEqual(["account real true", "account paper false"]);
});

test("a double press leaves the real account and does not ask for it again: the key has just changed its meaning", () => {
  vi.useFakeTimers();
  react(() => desk({ account: "real" }));
  const click = (): void => react(() => void page.get(".account-key").dispatchEvent(new MouseEvent("click", { detail: 1, bubbles: true })));
  vi.advanceTimersByTime(400);

  click();
  react(() => desk({ account: "paper" }));
  click();

  expect(server.calls).toEqual(["account paper false"]);
  expect(question.value).toBeNull();

  vi.advanceTimersByTime(400);
  click();
  expect(question.value).not.toBeNull();
  answerQuestion(false);
});

test("open trades of the other account are not forgotten", () => {
  expect(page.get(".account-key").dataset["other"]).toBe("false");

  react(() => desk({ other: { account: "real", text: "MES +1, 2 orders", isBad: false } }));
  expect(wide(".note")).toBe("Real account: MES +1, 2 orders");
  expect(page.get(".account-key").dataset["other"]).toBe("true");
  expect(page.get(".account-key").title).toBe("Real account: MES +1, 2 orders. Press to change to it");

  react(() => desk({ account: "real", other: { account: "paper", text: "2 orders", isBad: false } }));
  expect(wide(".note")).toBe("Paper account: 2 orders");
});

test("a trade of the other account that needs help is told in red, in full and aloud", () => {
  const text = "1 MESH7 is open without a stop (MES +1, 1 order)";
  react(() => desk({ other: { account: "real", text: "MES +1, 2 orders", isBad: false } }));
  expect([page.get(".note").getAttribute("role"), page.get(".note").dataset["level"]]).toEqual([null, undefined]);

  react(() => desk({ other: { account: "real", text, isBad: true } }));

  const chip = page.get(".note");
  expect([chip.getAttribute("role"), chip.dataset["level"], chip.title]).toEqual(["alert", "bad", `Real account: ${text}`]);
  expect(page.get(".account-key").title).toBe(`Real account: ${text}. Press to change to it`);
});

test("a simulation says so", () => {
  expect(page.root.textContent).not.toContain("Simulation");

  react(() => greeted({ isSimulated: true }));

  expect(page.root.textContent).toContain("Simulation");
});

// --- the roll ---

function roll(state: "planned" | "waiting"): void {
  if (market.value !== null) market.value = { ...market.value, roll: { date: "2027-03-15", next: "MESM7", state } };
}

test("a coming roll is mentioned", () => {
  react(() => roll("planned"));

  expect(page.text(".note")).toBe("MESM7 from 15 Mar");
});

test("a roll that waits can be done now", () => {
  react(() => roll("waiting"));
  expect(key("Roll to MESM7 now").title).toBe(
    "The roll waits for the position or the orders in MESH7. It works as soon as they are gone.",
  );

  press("Roll to MESM7 now");

  expect(server.calls).toEqual(["roll MES"]);
});

test("the reason for the wait comes from the desk when it has one for this symbol", () => {
  react(() => {
    roll("waiting");
    const alert = { kind: "roll", level: "warn", orderIds: [], missing: null } as const;
    desk({
      alerts: [
        { ...alert, subject: "NQ", text: "NQ waits." },
        { ...alert, subject: "MES", text: "1 contract of MESH7 is open." },
      ],
    });
  });

  expect(key("Roll to MESM7 now").title).toBe("1 contract of MESH7 is open.");
});

// --- who may only look on ---

test("a page that may not trade says how that can be changed, and has no account and no roll key", () => {
  react(() => {
    greeted({ canTrade: false, address: "192.168.1.20" });
    trade.value = null;
    roll("waiting");
  });

  const hint = "View only. To trade here add 192.168.1.20 to server.trading_clients in config/app.json.";
  expect(page.text(".view-only-hint")).toBe(hint);
  expect(page.text(".view-only-mark")).toBe("View only");
  expect(page.get(".view-only").title).toBe(hint);
  expect(page.all(".account-key")).toHaveLength(0);
  expect(page.root.textContent).toContain("The roll to MESM7 waits");
  expect(page.all("button").map(nameOf)).not.toContain("Roll to MESM7 now");
});

test("the time left stands in the header where there is no panel for it", () => {
  expect(page.all('[role="timer"]')).toHaveLength(0);

  react(() => greeted({ canTrade: false }));

  expect(page.all('[role="timer"]')).toHaveLength(1);
});

test("before the server has greeted there is only the state of the link", () => {
  react(() => {
    hello.value = null;
    market.value = null;
    trade.value = null;
    isGreeted.value = false;
  });

  expect(wide(".link")).not.toBe("Live");
  expect(page.all("button.account-key, .symbols > button")).toHaveLength(0);
  expect(page.root.textContent).not.toContain("View only");
});
