/** The two requests for the document of drawings, docs/protocol.md 5. A failure is a result here, not an error. */

import type { DrawingsDocument } from "./document.ts";

/**
 * `moved`: the active contract is another one by now. `refused` and `tooLarge`: the same document will not be
 * accepted later either. `failed`: it may be next time.
 */
export type SaveResult = "saved" | "moved" | "refused" | "tooLarge" | "failed";

const TIMEOUT_MS = 10_000;
/** Browsers let requests outlive the page only up to 64 KiB. */
const MAX_KEPT_BYTES = 60_000;

/** `month`: of the contract on the chart, for its prices. Null when there was no answer. What it holds is for `readDocument`. */
export async function loadDocument(family: string, month: string): Promise<{ readonly raw: unknown } | null> {
  const address = `${addressOf(family)}?${new URLSearchParams({ month })}`;
  return ask(address, {}, async (response) => (response.ok ? { raw: await response.json() } : null)).catch(() => null);
}

export async function saveDocument(family: string, document: DrawingsDocument): Promise<SaveResult> {
  const body = JSON.stringify(document);
  const options = {
    method: "PUT",
    headers: { "content-type": "application/json" },
    body,
    keepalive: new TextEncoder().encode(body).length <= MAX_KEPT_BYTES,
  };
  return ask(addressOf(family), options, resultOf).catch(() => "failed" as const);
}

function resultOf({ ok, status }: Response): SaveResult {
  if (ok) return "saved";
  if (status === 409) return "moved";
  if (status === 413) return "tooLarge";
  return status >= 400 && status < 500 ? "refused" : "failed";
}

const addressOf = (family: string): string => `/api/drawings/${encodeURIComponent(family)}`;

async function ask<T>(address: string, options: RequestInit, read: (response: Response) => T | Promise<T>): Promise<T> {
  const giveUp = new AbortController();
  const timer = setTimeout(() => giveUp.abort(), TIMEOUT_MS);
  try {
    return await read(await fetch(address, { ...options, signal: giveUp.signal }));
  } finally {
    clearTimeout(timer);
  }
}
