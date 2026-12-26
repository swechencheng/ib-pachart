/** The signal pad: stop entries behind the last bar and behind the running one, around a picture of both. */

import { useComputed } from "@preact/signals";
import type { JSX } from "preact";
import { timeText } from "../format.ts";
import { Candles } from "./candles.tsx";
import { useOldPad } from "./old_pad.ts";
import { OrderKey } from "./order_key.tsx";
import { painted } from "./painted.ts";

export function SignalPad(): JSX.Element {
  return (
    <section class="pad" aria-label="Signal bars" data-old={useOldPad()}>
      <BarName name="Last bar" of="now" />
      <BarName name="This bar" of="close" />
      <OrderKey kind="now" side={1} />
      <OrderKey kind="close" side={1} />
      <Candles />
      <OrderKey kind="now" side={-1} />
      <OrderKey kind="close" side={-1} />
    </section>
  );
}

function BarName({ name, of }: { readonly name: string; readonly of: "now" | "close" }): JSX.Element {
  const start = useComputed(() => {
    const time = painted.pad.value?.[of]?.time;
    return time === undefined ? "" : timeText(time);
  });
  return (
    <div class="pad-name">
      <b>{name}</b>
      <span>{start}</span>
    </div>
  );
}
