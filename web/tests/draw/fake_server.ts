/** The drawings part of the server, as pachart/server/drawings.py does it, behind `fetch`. */

import { vi } from "vitest";

interface Saved {
  readonly version: number;
  readonly month: string;
  readonly drawings: readonly unknown[];
}

export interface FakeServer {
  /** The month of the active contract. */
  month: string;
  /** The month another chart of the family still shows, because its roll waits for an open trade. */
  waiting: string | null;
  /** The month the page has asked for last. */
  asked: string | null;
  /** Ticks since an earlier month; a month without one makes the shift unknown. */
  readonly spreads: Map<string, number>;
  readonly saved: Map<string, Saved>;
  /** "GET ES", "PUT ES" in the order of arrival. */
  readonly log: string[];
  /** Whether the last PUT may outlive the page. */
  isKept: boolean;
  /** Instead of the right answer. */
  fail: (() => Response | Promise<Response>) | null;
  /** Answers wait until `release` is called. */
  hold(): void;
  release(): void;
}

export function startServer(month = "202703"): FakeServer {
  let gate: { readonly open: Promise<void>; readonly release: () => void } | null = null;
  const server: FakeServer = {
    month,
    waiting: null,
    asked: null,
    spreads: new Map(),
    saved: new Map(),
    log: [],
    isKept: false,
    fail: null,
    hold() {
      let release = (): void => undefined;
      const open = new Promise<void>((resolve) => {
        release = resolve;
      });
      gate = { open, release };
    },
    release() {
      gate?.release();
      gate = null;
    },
  };
  const isShown = (which: string | null): which is string => which !== null && [server.month, server.waiting].includes(which);
  const spreadSince = (which: string): number => (which === server.month ? 0 : (server.spreads.get(which) ?? Number.NaN));
  const read = (family: string): Response => {
    const document = server.saved.get(family);
    const shown = isShown(server.asked) ? server.asked : server.month;
    const isCurrent = document === undefined || document.month === shown;
    const distance = isCurrent ? 0 : spreadSince(document.month) - spreadSince(shown);
    const shift = Number.isNaN(distance) ? null : distance;
    return Response.json({ version: 1, month: shown, shift, drawings: document?.drawings ?? [] });
  };
  const write = (family: string, body: string): Response => {
    const document = JSON.parse(body) as Saved;
    if (!isShown(document.month)) return new Response("", { status: 409 });
    server.saved.set(family, document);
    return new Response(null, { status: 204 });
  };
  vi.stubGlobal("fetch", async (address: string, options: RequestInit = {}) => {
    const { pathname, searchParams } = new URL(address, "http://page");
    const family = decodeURIComponent(pathname.replace("/api/drawings/", ""));
    const method = options.method ?? "GET";
    if (method === "GET") server.asked = searchParams.get("month");
    server.log.push(`${method} ${family}`);
    if (method === "PUT") server.isKept = options.keepalive === true;
    const answer = (): Response | Promise<Response> =>
      server.fail?.() ?? (method === "PUT" ? write(family, String(options.body)) : read(family));
    const aborted = new Promise<never>((_, reject) => {
      options.signal?.addEventListener("abort", () => reject(new DOMException("too late", "AbortError")));
    });
    await Promise.race([gate?.open, aborted.catch(() => undefined)]);
    options.signal?.throwIfAborted();
    return answer();
  });
  return server;
}

export const status = (code: number): (() => Response) => () => new Response("", { status: code });
export const offline = (): Promise<Response> => Promise.reject(new TypeError("Failed to fetch"));
