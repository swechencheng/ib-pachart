/** What the drawings leave on the canvas of a fake chart. */

import { type FakeChart, PANE } from "./fake_chart.ts";

export interface Mark {
  readonly kind: "stroke" | "fill" | "text";
  readonly color: string;
  /** The steps of the path, or the words. */
  readonly what: string;
}

/** Writes down its steps: "moveTo 10 20 lineTo 30 40". */
class FakePath {
  readonly steps: string[] = [];

  constructor(steps = "") {
    if (steps !== "") this.steps.push(steps);
    return new Proxy(this, {
      get: (path, name) =>
        name === "steps" ? path.steps : (...at: readonly number[]) => void path.steps.push([String(name), ...at].join(" ")),
    });
  }
}

/** Paint the drawings once. */
export function paintOf(chart: FakeChart): readonly Mark[] {
  Object.assign(globalThis, { Path2D: FakePath });
  const marks: Mark[] = [];
  const state: Record<string, unknown> = { globalAlpha: 1 };
  const steps = (path: FakePath | undefined): string => path?.steps.join(" ") ?? "";
  const methods: Record<string, unknown> = {
    stroke: (path?: FakePath) => marks.push({ kind: "stroke", color: String(state["strokeStyle"]), what: steps(path) }),
    fill: (path?: FakePath) => marks.push({ kind: "fill", color: String(state["fillStyle"]), what: steps(path) }),
    fillText: (text: string) => marks.push({ kind: "text", color: String(state["fillStyle"]), what: text }),
    measureText: (text: string) => ({ width: text.length * 7, fontBoundingBoxAscent: 10, fontBoundingBoxDescent: 3 }),
  };
  const context = new Proxy(state, {
    get: (target, name) => target[String(name)] ?? methods[String(name)] ?? (() => undefined),
  });
  const target = {
    useMediaCoordinateSpace: (draw: (scope: unknown) => void) =>
      draw({ context, mediaSize: { width: PANE.width, height: PANE.height } }),
  };
  for (const view of chart.primitives.flatMap((primitive) => primitive.paneViews?.() ?? [])) {
    view.renderer()?.draw(target as never);
  }
  return marks;
}

export const wordsOn = (chart: FakeChart): readonly string[] =>
  paintOf(chart).flatMap(({ kind, what }) => (kind === "text" ? [what] : []));
