/** The frame of the page. It creates what the layout shows and nothing else. */

import type { ComponentChildren, JSX } from "preact";
import { useErrorBoundary, useLayoutEffect, useRef } from "preact/hooks";
import { reportOnce } from "../net/report.ts";
import { canTrade, hello, layout, trade } from "../state.ts";
import { Countdown } from "./countdown.tsx";
import { Header } from "./header.tsx";
import { mountMainChart, mountSideChart } from "./mount.ts";
import type { ShellParts } from "./parts.ts";
import { PhoneHeader } from "./phone.tsx";
import { QuestionDialog } from "./question.tsx";
import { StaleVeil } from "./stale.tsx";
import { Toasts } from "./toasts.tsx";

interface Props {
  readonly parts: ShellParts;
}

export function Shell({ parts }: Props): JSX.Element {
  const isPhone = layout.value === "phone";
  const isWide = layout.value === "wide";
  const hasPanel = canTrade.value && !isPhone;
  // The charts wait for the first word of the server: only then it is known what stands beside them.
  const isKnown = hello.value !== null;
  return (
    <div
      class="shell"
      data-layout={layout.value}
      data-can-trade={hasPanel}
      data-account={hasPanel ? trade.value?.account : undefined}
    >
      {isPhone ? <PhoneHeader /> : <Header />}
      <main class="charts" data-alone={!isWide}>
        {isKnown && isWide && <SideChart frame="15m" parts={parts} />}
        {isKnown && isWide && <SideChart frame="1h" parts={parts} />}
        {isKnown && <MainChart isPhone={isPhone} parts={parts} />}
      </main>
      {hasPanel && <Panel parts={parts} />}
      <QuestionDialog />
    </div>
  );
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
        <StaleVeil />
        <Toasts />
      </div>
    </section>
  );
}

function Panel({ parts: { TradingPanel } }: Props): JSX.Element {
  return (
    <aside class="panel" aria-label="Trading">
      <Countdown />
      <Guard words="The panel has stopped working. Your orders stay at the broker. Load the page again.">
        <TradingPanel />
      </Guard>
    </aside>
  );
}

/** What fails inside of it is replaced by a sentence, and the rest of the page goes on. */
function Guard({ words, children }: { readonly words: string; readonly children: ComponentChildren }): JSX.Element {
  const [error] = useErrorBoundary((failure: unknown) => reportOnce(words, failure));
  if (error === undefined) return <>{children}</>;
  return (
    <p class="failure" role="alert">
      {words}
    </p>
  );
}
