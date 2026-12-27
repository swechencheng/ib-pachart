/** The field in which the trader writes a text on the chart, at the place where its words will stand. */

import type { JSX } from "preact";
import { useLayoutEffect, useRef } from "preact/hooks";
import type { PriceChart } from "../chart/api.ts";
import type { Drawing } from "./drawing.ts";
import type { DrawingLayer } from "./layer.ts";

interface Props {
  readonly chart: PriceChart;
  readonly layer: DrawingLayer;
}

interface FieldProps extends Props {
  readonly text: Drawing;
}

export function TextField({ chart, layer }: Props): JSX.Element | null {
  const text = layer.writing.value;
  return text === null ? null : <Field key={text.id} text={text} chart={chart} layer={layer} />;
}

function Field(props: FieldProps): JSX.Element {
  const field = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => (field.current === null ? undefined : write(field.current, props)), []);
  const { text, look } = props.text;
  return <textarea class="drawing-text" ref={field} aria-label="Text on the chart" rows={1} spellcheck={false} data-color={look.color} defaultValue={text} />;
}

/** So long can the click that has opened the field go on to take the focus from it. */
const OPENING_MS = 500;
/** What Safari calls the Enter that only ends the input of a Chinese word. */
const PART_OF_INPUT = 229;

/** Looks after the field until the result is called. What was typed is never lost, only Escape drops it. */
function write(field: HTMLTextAreaElement, { text: { id }, chart, layer }: FieldProps): () => void {
  const openedAt = performance.now();
  const listening = new AbortController();
  const { signal } = listening;
  const end = (words: string | null): void => {
    if (layer.writing.peek()?.id === id) layer.endWriting(words);
  };
  const focus = (): void => field.focus({ preventScroll: true });

  const onKeyDown = (event: KeyboardEvent): void => {
    const isPartOfInput = event.isComposing || event.keyCode === PART_OF_INPUT;
    const isEnd = event.key === "Escape" || (event.key === "Enter" && !event.shiftKey);
    if (isPartOfInput || !isEnd) return;
    event.preventDefault();
    end(event.key === "Escape" ? null : field.value);
  };
  const onBlur = (): void => {
    if (!document.hasFocus()) return; // the trader looks into another window
    if (performance.now() - openedAt < OPENING_MS) setTimeout(focus);
    else end(field.value);
  };
  const onPress = ({ target }: PointerEvent): void => {
    if (target !== field) end(field.value);
  };
  field.addEventListener("keydown", onKeyDown, { signal });
  field.addEventListener("blur", onBlur, { signal });
  // In the capture phase, so that the words are kept before the press selects or moves something, and before a page
  // that goes away sends its drawings.
  window.addEventListener("pointerdown", onPress, { signal, capture: true });
  window.addEventListener("pagehide", () => end(field.value), { signal, capture: true });

  const place = (): void => placeAt(field, chart, layer);
  place();
  const stopPlacing = chart.onPaint(place);
  focus();
  field.setSelectionRange(field.value.length, field.value.length);
  return () => {
    stopPlacing();
    listening.abort();
    end(field.value);
  };
}

/** The place of the text can change under the field, when the contract rolls. */
function placeAt(field: HTMLElement, chart: PriceChart, { axis, writing }: DrawingLayer): void {
  const point = writing.peek()?.points[0];
  if (point === undefined) return;
  const [x, y] = [axis.xOf(point.time), chart.yOf(point.ticks)];
  if (x === null || y === null) return;
  field.style.setProperty("--x", `${x}px`);
  field.style.setProperty("--y", `${y}px`);
}
