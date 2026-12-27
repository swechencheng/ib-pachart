/**
 * A page on which the real chart library works without a browser: canvases write down what is drawn on them,
 * elements have a size, and a frame comes when a test asks for it.
 */

import { vi } from "vitest";

export interface Stroke {
  readonly name: string;
  readonly args: readonly unknown[];
  /** The colour that was set, of the text and areas or of the lines. */
  readonly fill: string;
  readonly line: string;
  readonly alpha: number;
  readonly dash: readonly number[];
  readonly canvas: HTMLCanvasElement;
}

export interface Stage {
  readonly root: HTMLElement;
  /** Lets `ms` pass and then runs one frame. Returns what was drawn in it. */
  frame(ms?: number): readonly Stroke[];
  /** How many callbacks wait for the next frame. */
  waiting(): number;
  resize(width: number, height: number): void;
  hide(isHidden: boolean): void;
  /** Whether the trader has asked his system for less movement. */
  calm(isCalm: boolean): void;
}

const MILLISECONDS = 16;
/** After a touch the library takes the events of a mouse for its echo, and there might have been one at the time 0. */
const ECHO_MS = 500;

/** A stage that is still open is closed first. */
export function openStage(width = 800, height = 500): Stage {
  closeStage();
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval", "Date", "performance"] });
  vi.advanceTimersByTime(ECHO_MS);
  const size = { width, height };
  const frames = stubFrames();
  const observers = stubSize(size);
  const strokes = stubCanvas();
  stubColours();
  const root = document.createElement("div");
  document.body.append(root);
  return {
    root,
    frame(ms = MILLISECONDS) {
      vi.advanceTimersByTime(ms);
      strokes.length = 0;
      if (!document.hidden) frames.run();
      return [...strokes];
    },
    waiting: () => frames.count(),
    resize(newWidth, newHeight) {
      Object.assign(size, { width: newWidth, height: newHeight });
      for (const tell of observers) tell();
    },
    hide(isHidden) {
      vi.spyOn(document, "hidden", "get").mockReturnValue(isHidden);
      document.dispatchEvent(new Event("visibilitychange"));
    },
    calm(isCalm) {
      vi.spyOn(window, "matchMedia").mockImplementation((query) => {
        const matches = isCalm && query.includes("reduced-motion");
        // The library still uses the old names. Without them a test that fails would hide its reason behind other errors.
        const old = { addListener() {}, removeListener() {} };
        return Object.assign(new EventTarget(), { matches, media: query, ...old }) as unknown as MediaQueryList;
      });
    },
  };
}

export function closeStage(): void {
  document.body.replaceChildren();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
}

/** Callbacks run in the order in which they were asked for, those of a running frame wait for the next one. */
function stubFrames(): { run(): void; count(): number } {
  const waiting = new Map<number, FrameRequestCallback>();
  let last = 0;
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
    waiting.set(++last, callback);
    return last;
  });
  vi.stubGlobal("cancelAnimationFrame", (id: number) => waiting.delete(id));
  return {
    run() {
      const due = Array.from(waiting.keys());
      for (const id of due) {
        const callback = waiting.get(id);
        waiting.delete(id);
        callback?.(performance.now());
      }
    },
    count: () => waiting.size,
  };
}

/** An element is as large as its style says, all others are as large as the stage. */
function stubSize(size: { width: number; height: number }): Set<() => void> {
  const rectOf = ({ style }: HTMLElement): DOMRect =>
    new DOMRect(0, 0, Number.parseFloat(style.width) || size.width, Number.parseFloat(style.height) || size.height);
  const observers = new Set<() => void>();
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
    return rectOf(this);
  });
  vi.stubGlobal(
    "ResizeObserver",
    class {
      readonly #callback: ResizeObserverCallback;
      readonly #targets: Element[] = [];
      readonly #tell = (): void => {
        const contentRect = new DOMRect(0, 0, size.width, size.height);
        const entries = this.#targets.map((target) => ({ target, contentRect }) as unknown as ResizeObserverEntry);
        this.#callback(entries, this as unknown as ResizeObserver);
      };
      constructor(callback: ResizeObserverCallback) {
        this.#callback = callback;
        observers.add(this.#tell);
      }
      observe(target: Element): void {
        this.#targets.push(target);
      }
      unobserve(): void {}
      disconnect(): void {
        observers.delete(this.#tell);
      }
    },
  );
  return observers;
}

function stubCanvas(): Stroke[] {
  const strokes: Stroke[] = [];
  const contexts = new WeakMap<HTMLCanvasElement, unknown>();
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(function (this: HTMLCanvasElement) {
    const known = contexts.get(this) ?? recorder(this, strokes);
    contexts.set(this, known);
    return known as never;
  });
  return strokes;
}

/** A drawing context that knows its colours and forgets them again with `restore`. */
function recorder(canvas: HTMLCanvasElement, strokes: Stroke[]): unknown {
  const plain = { fillStyle: "", strokeStyle: "", globalAlpha: 1, dash: [] as readonly number[], canvas };
  let state: Record<string, unknown> = { ...plain };
  const saved: Record<string, unknown>[] = [];
  const own: Record<string, (...args: never[]) => unknown> = {
    measureText: (text: string) => ({ width: text.length * 6, actualBoundingBoxAscent: 8, actualBoundingBoxDescent: 0 }),
    save: () => void saved.push({ ...state }),
    restore: () => void (state = saved.pop() ?? state),
    setLineDash: (dash: readonly number[]) => void (state["dash"] = dash),
  };
  return new Proxy(state, {
    get: (_, name) => {
      const known = own[String(name)] ?? state[String(name)];
      if (known !== undefined) return known;
      return (...args: unknown[]) =>
        void strokes.push({
          name: String(name),
          args,
          fill: String(state["fillStyle"]),
          line: String(state["strokeStyle"]),
          alpha: Number(state["globalAlpha"]),
          dash: state["dash"] as readonly number[],
          canvas,
        });
    },
    set: (_, name, value) => {
      state[String(name)] = value;
      return true;
    },
  });
}

/** The library asks the browser what a colour is; happy-dom gives it back as it was written. */
function stubColours(): void {
  const original = window.getComputedStyle.bind(window);
  vi.spyOn(window, "getComputedStyle").mockImplementation((element) => {
    const { color } = original(element);
    const parts = /^#(..)(..)(..)(..)?$/.exec(color)?.slice(1).map((part) => Number.parseInt(part ?? "ff", 16));
    const [red, green, blue, alpha = 255] = parts ?? [];
    return { color: parts === undefined ? color : `rgba(${red}, ${green}, ${blue}, ${alpha / 255})` } as CSSStyleDeclaration;
  });
}
