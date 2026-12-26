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
  const read = (family: string): Response => {
    const document = server.saved.get(family);
    const isCurrent = document === undefined || document.month === server.month;
    const shift = isCurrent ? 0 : (server.spreads.get(document.month) ?? null);
    return Response.json({ version: 1, month: server.month, shift, drawings: document?.drawings ?? [] });
  };
  const write = (family: string, body: string): Response => {
    const document = JSON.parse(body) as Saved;
    if (document.month !== server.month) return new Response("", { status: 409 });
    server.saved.set(family, document);
    return new Response(null, { status: 204 });
  };
  vi.stubGlobal("fetch", async (url: string, options: RequestInit = {}) => {
    const family = decodeURIComponent(url.replace("/api/drawings/", ""));
    const method = options.method ?? "GET";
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
