/** Asks before something dangerous happens. Everything but the one key that goes on means no. */

import type { JSX } from "preact";
import { useId, useLayoutEffect, useRef } from "preact/hooks";
import { type Question, question } from "../state.ts";
import { HoldKey } from "./hold_key.tsx";
import { Modal } from "./modal.tsx";

export function QuestionDialog(): JSX.Element | null {
  const asked = question.value;
  // The question itself is the key: a new one never takes over the focus or a key that is being held.
  return asked === null ? null : <Asked key={asked} {...asked} />;
}

function Asked({ title, text, yes, isHeld, answer }: Question): JSX.Element {
  const id = useId();
  const cancel = useRef<HTMLButtonElement>(null);
  useLayoutEffect(() => cancel.current?.focus(), []);
  return (
    <Modal class="dialog" labelledBy={id} onClose={() => answer(false)}>
      <h2 id={id}>{title}</h2>
      <p>{text}</p>
      <div class="dialog-keys">
        <button type="button" class="plain-key" ref={cancel} onClick={() => answer(false)}>
          Cancel
        </button>
        {isHeld ? (
          <HoldKey text={yes} onHeld={() => answer(true)} />
        ) : (
          <button type="button" class="danger-key" onClick={() => answer(true)}>
            {yes}
          </button>
        )}
      </div>
    </Modal>
  );
}
