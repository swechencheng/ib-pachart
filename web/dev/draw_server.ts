/**
 * The part of the server that keeps the drawings, played by this browser: they are still there after a refresh, and
 * another tab has the same ones. It can fail, be slow and change to the next contract.
 */

const KEY = "dev.drawings.";
/** By how much the next contract is higher, in ticks. */
const SPREAD = 230;

export type Mood = "well" | "slow" | "down";

export interface DrawingsServer {
  mood: Mood;
  /** Delivery month of the active contract. */
  month: string;
  put(family: string, document: unknown): void;
}

export function serveDrawings(month: string): DrawingsServer {
  const server: DrawingsServer = {
    mood: "well",
    month,
    put: (family, document) => localStorage.setItem(KEY + family, JSON.stringify(document)),
  };
  const toOthers = window.fetch.bind(window);
  window.fetch = async (input, options) => {
    const [, family] = /^\/api\/drawings\/(\w+)(?:\?|$)/.exec(String(input)) ?? [];
    if (family === undefined) return toOthers(input, options);
    if (server.mood === "slow") await new Promise((resolve) => setTimeout(resolve, 3000));
    if (server.mood === "down") throw new TypeError("the server of the playground is down");
    return options?.method === "PUT" ? save(server, family, String(options.body)) : read(server, family);
  };
  return server;
}

function read({ month }: DrawingsServer, family: string): Response {
  const saved = JSON.parse(localStorage.getItem(KEY + family) ?? "null");
  const shift = saved === null || saved.month === month ? 0 : SPREAD;
  return Response.json({ version: 1, drawings: [], ...saved, month, shift });
}

function save(server: DrawingsServer, family: string, body: string): Response {
  const document = JSON.parse(body);
  if (document.month !== server.month) return new Response("", { status: 409 });
  server.put(family, document);
  return new Response(null, { status: 204 });
}
