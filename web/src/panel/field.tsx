/** A field for a number: contracts, a distance, a price. */

import type { JSX, TargetedKeyboardEvent } from "preact";
import { useLayoutEffect, useMemo, useRef } from "preact/hooks";
import { createEdit, type Edit, type EditOptions } from "./edit.ts";

export interface FieldProps extends EditOptions {
  /** What the number is, for a screen reader. */
  readonly label: string;
  readonly isOff?: boolean;
  /** Tells whether the text means nothing at the moment. */
  readonly onWrong?: (isWrong: boolean) => void;
  /** What an empty field begins with when somebody clicks into it. */
  readonly start?: () => number | null;
  /** The field was opened to be typed into. */
  readonly takesFocus?: boolean;
  /** Enter, Escape or leaving have ended the typing. */
  readonly onDone?: (by: "key" | "leaving") => void;
}

const BIG_STEP = 4;

export function Field(props: FieldProps): JSX.Element {
  const edit = useEdit(props);
  const input = useRef<HTMLInputElement>(null);
  useLayoutEffect(() => {
    if (props.takesFocus === true) input.current?.focus();
  }, []);
  return (
    <input
      ref={input}
      class="field"
      type="text"
      inputMode="decimal"
      autoComplete="off"
      spellcheck={false}
      aria-label={props.label}
      aria-invalid={edit.isWrong}
      disabled={props.isOff}
      value={edit.text}
      onFocus={({ currentTarget }) => begin(currentTarget, edit, props)}
      onClick={({ currentTarget }) => selectAgain(currentTarget, edit)}
      onInput={({ currentTarget }) => edit.type(currentTarget.value)}
      onKeyDown={(event) => onKey(event, edit, props)}
      onBlur={({ currentTarget }) => {
        // Another window is in front now. In this one the trader has not left the field.
        if (document.activeElement === currentTarget) return;
        if (currentTarget.disabled) edit.forget();
        else edit.finish();
        props.onDone?.("leaving");
      }}
    />
  );
}

/** What is typed belongs to this field and is forgotten with it. The functions may change with every rendering. */
function useEdit(props: FieldProps): Edit {
  const newest = useRef(props);
  newest.current = props;
  const edit = useMemo(
    () =>
      createEdit({
        value: props.value,
        counts: props.counts,
        write: (value) => newest.current.write(value),
        read: (text) => newest.current.read(text),
        step: (from, by) => newest.current.step(from, by),
        apply: (value) => newest.current.apply(value),
        refuse: () => newest.current.refuse?.(),
      }),
    [],
  );
  // The browser tells a field that vanishes that it was left. By then the edit has to be over.
  useLayoutEffect(() => () => edit.stop(), []);
  useLayoutEffect(() => edit.isWrong.subscribe((isWrong) => newest.current.onWrong?.(isWrong)), []);
  return edit;
}

function begin(field: HTMLInputElement, edit: Edit, { value, start, apply }: FieldProps): void {
  const first = value.peek() === null ? (start?.() ?? null) : null;
  if (first !== null) apply(first);
  edit.begin();
  selectSoon(field, edit);
}

/**
 * Once more a moment later: only then a new text is in the field, and the mouse has put its caret there. By then the
 * trader may have begun to type, or have left: selecting would draw the next Tab back to this field.
 */
function selectSoon(field: HTMLInputElement, edit: Edit): void {
  field.select();
  setTimeout(() => {
    if (document.activeElement === field && !edit.isTyping.peek()) field.select();
  });
}

/**
 * After Enter the field keeps the focus, so the next click does not begin anew: it would only put the caret into the
 * number, and the next one would be typed into its middle. What the mouse has marked on purpose stays marked.
 */
function selectAgain(field: HTMLInputElement, edit: Edit): void {
  const isCaret = field.selectionStart === field.selectionEnd;
  if (isCaret && !edit.isTyping.peek()) field.select();
}

function onKey(event: TargetedKeyboardEvent<HTMLInputElement>, edit: Edit, { onDone }: FieldProps): void {
  const field = event.currentTarget;
  const size = event.shiftKey ? BIG_STEP : 1;
  switch (event.key) {
    case "ArrowUp":
      edit.step(size);
      break;
    case "ArrowDown":
      edit.step(-size);
      break;
    case "Enter":
      edit.finish();
      selectSoon(field, edit);
      onDone?.("key");
      break;
    case "Escape":
      edit.giveUp();
      onDone?.("key");
      break;
    default:
      return;
  }
  event.preventDefault();
}
