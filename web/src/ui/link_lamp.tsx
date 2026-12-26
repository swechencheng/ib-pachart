import type { JSX } from "preact";
import { linkInfo } from "./link_state.ts";
import { Short } from "./short.tsx";

/** A dot in the colour of the state and what it means. The reason appears under the pointer. */
export function LinkLamp(): JSX.Element {
  const { state, text, short, reason } = linkInfo.value;
  const title = reason === "" ? text : `${text}. ${reason}`;
  return (
    <span class="link" role="status" data-state={state} title={title}>
      <Short text={text} rest={short} />
    </span>
  );
}
