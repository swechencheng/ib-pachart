/** The frame of the page. It creates what the layout shows and nothing else. */

import type { JSX } from "preact";
import { useLayoutEffect, useRef } from "preact/hooks";
import { canTrade, hello, isPanelShown, layout, trade } from "../state.ts";
import { Countdown } from "./countdown.tsx";
import { Guard } from "./guard.tsx";
import { Header } from "./header.tsx";
import { mountMainChart, mountSideChart } from "./mount.ts";
import type { ShellParts } from "./parts.ts";
import { PhoneHeader } from "./phone.tsx";
import { QuestionDialog } from "./question.tsx";
import { StaleVeil } from "./stale.tsx";
import { Toasts } from "./toasts.tsx";
import { Waiting } from "./waiting.tsx";

interface Props {
  readonly parts: ShellParts;
}

export function Shell({ parts }: Props): JSX.Element {
  const isPhone = layout.value === "phone";
  const isWide = layout.value === "wide";
  // The charts wait for the first word of the server: only then it is known what stands beside them.
  const isKnown = hello.value !== null;
  return (
    <div
      class="shell"
      data-layout={layout.value}
      data-can-trade={canTrade.value}
      data-account={canTrade.value ? trade.value?.account : undefined}
      onFocusOut={isPhone ? putBack : undefined}
    >
      <Guard words="The line above the chart has stopped working. Load the page again.">
        {isPhone ? <PhoneHeader /> : <Header />}
      </Guard>
      <main class="charts" data-alone={!isWide} data-empty={!isKnown}>
        {isKnown && isWide && <SideChart frame="15m" parts={parts} />}
        {isKnown && isWide && <SideChart frame="1h" parts={parts} />}
        {isKnown && <MainChart isPhone={isPhone} parts={parts} />}
        <Waiting />
      </main>
      {isPanelShown.value && <Panel hasClock={!isPhone} parts={parts} />}
      {isPhone && canTrade.value && <Bar parts={parts} />}
      <Guard words="A question could not be shown, so nothing was sent. Load the page again.">
        <QuestionDialog />
      </Guard>
    </div>
  );
}

/** Safari shifts the page to show a field above its keyboard and can leave it there, where no finger scrolls it back. */
function putBack({ relatedTarget }: FocusEvent): void {
  if (relatedTarget === null) window.scrollTo(0, 0);
}

function SideChart({ frame, parts }: Props & { readonly frame: "15m" | "1h" }): JSX.Element {
  const root = useRef<HTMLElement>(null);
  useLayoutEffect(() => (root.current === null ? undefined : mountSideChart(root.current, parts, frame)), []);
  return <section class="chart" data-frame={frame} aria-label={frame === "1h" ? "One-hour chart" : "15-minute chart"} ref={root} />;
}

/** The chart puts its own elements next to the notes, so those have one place that never changes. */
function MainChart({ isPhone, parts }: Props & { readonly isPhone: boolean }): JSX.Element {
  const root = useRef<HTMLElement>(null);
  useLayoutEffect(
    () => (root.current === null ? undefined : mountMainChart(root.current, parts, isPhone)),
    [isPhone],
  );
  return (
    <section class="chart" data-frame="5m" aria-label="Five-minute chart" ref={root}>
      <div class="chart-notes">
        <Guard words="The messages have stopped working. Load the page again.">
          <StaleVeil />
          <Toasts />
        </Guard>
      </div>
    </section>
  );
}

function Panel({ hasClock, parts: { TradingPanel } }: Props & { readonly hasClock: boolean }): JSX.Element {
  return (
    <aside class="panel" aria-label="Trading">
      {hasClock && (
        <Guard words="The clock has stopped working. Load the page again.">
          <Countdown />
        </Guard>
      )}
      <Guard words="The panel has stopped working. Your orders stay at the broker. Load the page again.">
        <TradingPanel />
      </Guard>
    </aside>
  );
}

function Bar({ parts: { TradeBar } }: Props): JSX.Element {
  return (
    <Guard words="The line below the chart has stopped working. Load the page again.">
      <TradeBar />
    </Guard>
  );
}
