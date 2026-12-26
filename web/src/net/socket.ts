/**
 * The WebSocket to the server. It comes back by itself, there is never more than one, and what an older one still
 * has to say is not heard any more.
 */

const RETRY_MS: readonly number[] = [250, 500, 1000, 2000];
const LONGEST_RETRY_MS = 3000;
/** The server says something at least every five seconds. */
const SILENCE_MS = 12_000;
/** The same when the device wakes up or is back online: then nobody wants to wait for the rest. */
const SILENCE_ON_WAKING_MS = 6000;
/** Only after a connection that held this long the waits start from the beginning. */
const STEADY_MS = 5000;
const CHECK_MS = 1000;

export interface SocketEvents {
  opened(): void;
  received(text: string): void;
  /** The connection is gone or could not be made. The next attempt comes by itself. */
  lost(): void;
}

export interface ServerSocket {
  /** False when no connection is open; then nothing was sent. */
  send(text: string): boolean;
  /** End it for good. */
  close(): void;
}

export function openSocket(url: string, events: SocketEvents): ServerSocket {
  const ending = new AbortController();
  let current: WebSocket | null = null;
  let silence = stopwatch();
  let failures = 0;
  let retry: ReturnType<typeof setTimeout> | undefined;

  const connect = (): void => {
    clearTimeout(retry);
    if (ending.signal.aborted) return;
    const socket = new WebSocket(url);
    current = socket;
    silence = stopwatch();
    let life: (() => number) | null = null;
    socket.addEventListener("open", () => {
      if (socket !== current) return;
      life = stopwatch();
      events.opened();
    });
    socket.addEventListener("message", (event: MessageEvent<string>) => {
      if (socket !== current) return;
      silence = stopwatch();
      events.received(event.data);
    });
    // An error is always followed by this.
    socket.addEventListener("close", () => {
      if (socket !== current) return;
      if (life !== null && life() >= STEADY_MS) failures = 0;
      giveUp();
      retry = setTimeout(connect, RETRY_MS[failures] ?? LONGEST_RETRY_MS);
      failures += 1;
    });
  };

  const giveUp = (): void => {
    current?.close();
    current = null;
    events.lost();
  };

  const wake = (): void => {
    if (current?.readyState === WebSocket.OPEN && silence() < SILENCE_ON_WAKING_MS) return;
    failures = 0;
    if (current !== null) giveUp();
    connect();
  };

  const checking = setInterval(() => {
    if (current === null || silence() < SILENCE_MS) return;
    giveUp();
    connect();
  }, CHECK_MS);
  const onVisibility = (): void => {
    if (document.visibilityState === "visible") wake();
  };
  window.addEventListener("online", wake, { signal: ending.signal });
  document.addEventListener("visibilitychange", onVisibility, { signal: ending.signal });
  connect();

  return {
    send(text) {
      if (current?.readyState !== WebSocket.OPEN) return false;
      current.send(text);
      return true;
    },
    close() {
      ending.abort();
      clearInterval(checking);
      clearTimeout(retry);
      current?.close();
      current = null;
    },
  };
}

/** Milliseconds since now. Of the two clocks one may stand still while the device sleeps. */
function stopwatch(): () => number {
  const timer = performance.now();
  const date = Date.now();
  return () => Math.max(performance.now() - timer, Date.now() - date);
}
