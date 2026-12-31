/**
 * The trading panel beside the five-minute chart, with a made-up market and a desk that stands still. The address chooses
 * what is there at first, for example `/dev/panel.html?show=long 1,price ticket&speed=0.001`; the keys at the left do the
 * same. Commands are written to the console; `slow` makes the answers take a second, `refuse` says no.
 */

import "../src/styles/tokens.css";
import "../src/styles/base.css";
import "../src/styles/shell.css";
import "../src/styles/chart.css";
import "../src/styles/panel.css";
import { type JSX, render } from "preact";
import { useLayoutEffect, useRef } from "preact/hooks";
import { createFiveMinuteChart } from "../src/chart/five.ts";
import { live } from "../src/data/live.ts";
import { listenToKeys } from "../src/keys.ts";
import { connectServer, server } from "../src/net/api.ts";
import { attachOrders } from "../src/orders/attach.ts";
import { TradingPanel } from "../src/panel/panel.tsx";
import type { Command } from "../src/protocol.ts";
import * as state from "../src/state.ts";
import { Countdown } from "../src/ui/countdown.tsx";
import { QuestionDialog } from "../src/ui/question.tsx";
import { Toasts } from "../src/ui/toasts.tsx";
import { SCENES } from "./panel_scenes.ts";
import { startWorld } from "./world.ts";

const wanted = new URLSearchParams(location.search);
const HOUR = 3600;
const SLOW_MS = 1000;

startWorld({ start: Number(wanted.get("start") ?? 20.4 * HOUR), ticksPerSecond: Number(wanted.get("speed") ?? 12) });
const world = server();
const sent: Command[] = [];
connectServer({
  ...world,
  async command(command) {
    sent.push(command);
    const answer = await world.command(command);
    await new Promise((resolve) => setTimeout(resolve, wanted.has("slow") ? SLOW_MS : 0));
    return wanted.has("refuse") ? { ...answer, ok: false, code: "stale_price", text: "The price has changed. Nothing was sent." } : answer;
  },
});
listenToKeys(window);

const play = (names: string): void => {
  for (const name of names.split(",")) SCENES[name]?.();
};

function Chart(): JSX.Element {
  const root = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    if (root.current === null) return undefined;
    const chart = createFiveMinuteChart(root.current, { isPhone: false });
    const detach = attachOrders(chart, { isPhone: false });
    return () => {
      detach();
      chart.dispose();
    };
  }, []);
  return (
    <section class="chart" data-frame="5m" ref={root}>
      <div class="chart-notes">
        <Toasts />
      </div>
    </section>
  );
}

function Page(): JSX.Element {
  return (
    <div class="shell" data-layout="wide" data-can-trade="true" data-account={state.trade.value?.account}>
      <header class="header">Trading panel</header>
      <main class="charts" data-alone="true">
        <Chart />
      </main>
      <aside class="panel" aria-label="Trading">
        <Countdown />
        <TradingPanel />
      </aside>
      <nav style={{ position: "fixed", left: "8px", top: "48px", zIndex: 9, display: "grid", gap: "2px" }}>
        {Object.keys(SCENES).map((name) => (
          <button key={name} type="button" onClick={() => play(name)}>
            {name}
          </button>
        ))}
      </nav>
      <QuestionDialog />
    </div>
  );
}

const page = document.getElementById("page");
play(wanted.get("show") ?? "");
if (page !== null) render(<Page />, page);
// For the scripts that take pictures and measure.
Object.assign(window, { __pachart: { live, state, play, sent } });
