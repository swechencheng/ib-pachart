import type { JSX } from "preact";
import { linkInfo } from "./link_state.ts";

/** A dot in the colour of the state and what it means. The reason appears under the pointer. */
export function LinkLamp(): JSX.Element {
  const { state, text, reason } = linkInfo.value;
  const title = reason === "" ? undefined : `${text}. ${reason}`;
  return (
    <span class="link" role="status" data-state={state} title={title}>
      <span>{text}</span>
    </span>
  );
}
