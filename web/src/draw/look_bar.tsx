/** The small bar at the selected drawings: how they look, and what else can be done with them. */

import { type Signal, useSignal } from "@preact/signals";
import type { ComponentChildren, JSX, RefObject } from "preact";
import { useLayoutEffect, useRef } from "preact/hooks";
import type { PriceChart } from "../chart/api.ts";
import { activeTool } from "../state.ts";
import { barPlace } from "./bar_place.ts";
import type { Book } from "./book.ts";
import type { Commands } from "./commands.ts";
import { type Color, COLORS, type Drawing, type Width, WIDTHS } from "./drawing.ts";
import { Icon, type IconName } from "./icons.tsx";
import { freeKeyboard } from "./keyboard.ts";
import type { DrawingLayer } from "./layer.ts";

interface Props {
  readonly chart: PriceChart;
  readonly layer: DrawingLayer;
  readonly book: Pick<Book, "drawings">;
  readonly commands: Commands;
}

const COLOR_NAMES: Readonly<Record<Color, string>> = {
  white: "White",
  grey: "Grey",
  lemon: "Lemon",
  lime: "Lime",
  orchid: "Orchid",
  pink: "Pink",
};
const LINES: Readonly<Record<Width, { readonly name: string; readonly icon: IconName }>> = {
  1: { name: "Thin line", icon: "thin" },
  2: { name: "Medium line", icon: "medium" },
  3: { name: "Thick line", icon: "thick" },
};

export function LookBar({ chart, layer, book, commands }: Props): JSX.Element | null {
  const pressX = useLastPress(chart);
  const ids = layer.selection.value;
  const isInTheWay = layer.isMoving.value || layer.writing.value !== null || activeTool.value !== null;
  const drawings = book.drawings.value.filter(({ id }) => ids.includes(id));
  if (isInTheWay || drawings.length === 0) return null;
  return <Bar chart={chart} layer={layer} drawings={drawings} commands={commands} pressX={pressX} />;
}

interface BarProps extends Pick<Props, "chart" | "layer" | "commands"> {
  readonly drawings: readonly Drawing[];
  readonly pressX: Signal<number>;
}

function Bar({ chart, layer, drawings, commands, pressX }: BarProps): JSX.Element {
  const bar = useRef<HTMLDivElement>(null);
  usePlace(bar, { chart, pressX: pressX.value, painted: () => layer.paintedOf(drawings.map(({ id }) => id)) });
  const isLocked = drawings.every((drawing) => drawing.isLocked);
  const [first, ...others] = drawings;
  const isOpenText = first?.kind === "text" && !first.isLocked && others.length === 0;
  return (
    <div class="look-bar" role="group" aria-label="Selected drawing" ref={bar} onMouseDown={freeKeyboard}>
      <LookKeys drawings={drawings} setLook={commands.setLook} />
      <div class="look-group">
        {isOpenText && <Key name="Change the text" icon="write" onPress={() => layer.startWriting(first.id)} />}
        <Key name="Lock" icon={isLocked ? "locked" : "open"} isPressed={isLocked} onPress={commands.toggleLock} />
        <Key name="Copy" icon="copy" onPress={commands.duplicateSelected} />
        <Key name="Delete" icon="delete" isOff={isLocked} onPress={commands.removeSelected} />
      </div>
    </div>
  );
}

/** Pressed is what all of the drawings have in common. */
function LookKeys({ drawings, setLook }: Pick<BarProps, "drawings"> & Pick<Commands, "setLook">): JSX.Element {
  const hasLines = drawings.some(({ kind }) => kind !== "text");
  const isDashed = drawings.every(({ look }) => look.isDashed);
  return (
    <>
      <div class="look-group">
        {COLORS.map((color) => (
          <Key key={color} name={COLOR_NAMES[color]} isPressed={drawings.every(({ look }) => look.color === color)} onPress={() => setLook({ color })}>
            <span class="swatch" data-color={color} />
          </Key>
        ))}
      </div>
      {hasLines && (
        <div class="look-group">
          {WIDTHS.map((width) => (
            <Key key={width} {...LINES[width]} isPressed={drawings.every(({ look }) => look.width === width)} onPress={() => setLook({ width })} />
          ))}
          <Key name="Dashed line" icon="dashed" isPressed={isDashed} onPress={() => setLook({ isDashed: !isDashed })} />
        </div>
      )}
    </>
  );
}

interface KeyProps {
  readonly name: string;
  readonly icon?: IconName;
  /** For switches and choices only. */
  readonly isPressed?: boolean;
  readonly isOff?: boolean;
  readonly onPress: () => void;
  readonly children?: ComponentChildren;
}

function Key({ name, icon, isPressed, isOff = false, onPress, children }: KeyProps): JSX.Element {
  return (
    <button type="button" class="look-key" aria-label={name} title={name} aria-pressed={isPressed} disabled={isOff} onClick={onPress}>
      {icon === undefined ? children : <Icon name={icon} />}
    </button>
  );
}

/** Where the trader pressed the chart last. */
function useLastPress(chart: PriceChart): Signal<number> {
  const pressX = useSignal(0);
  useLayoutEffect(() => {
    const element = chart.chart.chartElement();
    const onPress = ({ clientX }: PointerEvent): void => {
      pressX.value = clientX - element.getBoundingClientRect().left;
    };
    element.addEventListener("pointerdown", onPress, { capture: true });
    return () => element.removeEventListener("pointerdown", onPress, { capture: true });
  }, [chart]);
  return pressX;
}

const MARGIN = 4;

/**
 * The orders have their chips at the right edge, as wide as their words. Nothing of ours may cover them. This reads the
 * layout during a paint, which the chart forbids for good reason, but it takes less than 0.1 ms beside fourteen chips.
 */
function roomAtRight({ root, chart }: PriceChart): number {
  const { width } = chart.paneSize();
  const chips = [...root.querySelectorAll<HTMLElement>(".order-chip:not([hidden])")];
  return MARGIN + width - Math.min(width, ...chips.map((chip) => chip.offsetLeft));
}

interface PlaceOptions {
  readonly chart: PriceChart;
  readonly pressX: number;
  readonly painted: () => ReturnType<DrawingLayer["paintedOf"]>;
}

/** The bar follows its drawings through every paint, but it never runs away from the pointer that is on it. */
function usePlace(bar: RefObject<HTMLElement | null>, { chart, pressX, painted }: PlaceOptions): void {
  const isPointed = useRef(false);
  useLayoutEffect(() => {
    const element = bar.current;
    if (element === null) return undefined;
    const size = { width: element.offsetWidth, height: element.offsetHeight };
    const place = (): void => {
      if (isPointed.current) return;
      const spot = barPlace(painted(), { bar: size, pane: chart.chart.paneSize(), pressX, right: roomAtRight(chart) });
      element.style.setProperty("--x", `${Math.round(spot?.x ?? 0)}px`);
      element.style.setProperty("--y", spot === null ? "-100px" : `${Math.round(spot.y)}px`);
    };
    const come = (): void => void (isPointed.current = true);
    const leave = (): void => {
      isPointed.current = false;
      place();
    };
    element.addEventListener("pointerenter", come);
    element.addEventListener("pointerleave", leave);
    place();
    const stopPlacing = chart.onPaint(place);
    return () => {
      stopPlacing();
      element.removeEventListener("pointerenter", come);
      element.removeEventListener("pointerleave", leave);
    };
  });
}
