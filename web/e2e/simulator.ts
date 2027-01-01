import { type ChildProcess, spawn } from "node:child_process";
import { closeSync, copyFileSync, mkdirSync, mkdtempSync, openSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { test as base } from "@playwright/test";

const ROOT = resolve(import.meta.dirname, "../..");
const START_MS = 20_000;
const STOP_MS = 10_000;
/**
 * The simulated prices depend on nothing but the time, so every run meets the same ones. This is one minute into a bar
 * that stays inside the one before it: for two minutes its stop entries can be sent on both sides.
 */
const QUIET = "2027-01-13T16:16:00Z";

export interface AppConfig {
  readonly server: Readonly<Record<string, unknown>>;
  readonly [section: string]: unknown;
}

export interface SimulatorOptions {
  /** Seconds until the running five-minute bar ends. */
  readonly nextBarIn?: number;
  /** The time at which the simulated world starts, as an ISO string. */
  readonly startAt?: string;
  /** Changes the `app.json` of this simulator before the start. */
  readonly configure?: (app: AppConfig) => AppConfig;
}

/** The program itself, started from the command line, with a simulated market and broker and data of its own. */
export class Simulator {
  readonly url: string;
  readonly #folder: string;
  #process: ChildProcess | null = null;

  private constructor(port: number, readonly options: SimulatorOptions) {
    this.url = `http://127.0.0.1:${port}`;
    this.#folder = mkdtempSync(join(tmpdir(), "pachart-e2e-"));
  }

  static async start(options: SimulatorOptions = {}): Promise<Simulator> {
    const simulator = new Simulator(await freePort(), options);
    await simulator.run();
    return simulator;
  }

  async run(): Promise<void> {
    const { nextBarIn, startAt } = this.options;
    const log = openSync(this.#logFile, "a");
    this.#process = spawn(
      join(ROOT, ".venv/bin/python"),
      [
        "-m", "pachart", "run", "--sim", "--host", "127.0.0.1", "--port", new URL(this.url).port,
        "--data", join(this.#folder, "data"), "--config", this.#config(),
        ...(nextBarIn === undefined ? [] : ["--next-bar-in", String(nextBarIn)]),
        ...(startAt === undefined ? [] : ["--start-at", startAt]),
      ],
      { cwd: ROOT, stdio: ["ignore", log, log] },
    );
    closeSync(log);
    await until(() => this.#answers(), START_MS, () => `the simulator did not start:\n${this.log()}`);
  }

  /** `SIGKILL` is a crash. The data stay, so that `run()` goes on where it stopped. */
  async stop(signal: NodeJS.Signals = "SIGTERM"): Promise<void> {
    const running = this.#process;
    this.#process = null;
    if (running === null || running.exitCode !== null) return;
    const ended = new Promise((done) => running.once("exit", done));
    running.kill(signal);
    const late = setTimeout(() => running.kill("SIGKILL"), STOP_MS);
    await ended;
    clearTimeout(late);
  }

  /** As if somebody had deleted what the stopped program knew of its orders. They live on at the broker. */
  forgetOrders(): void {
    for (const part of ["", "-wal", "-shm"]) rmSync(join(this.#folder, "data", `paper.db${part}`), { force: true });
  }

  async end(): Promise<void> {
    await this.stop();
    rmSync(this.#folder, { recursive: true, force: true });
  }

  /** Makes something happen: jump, hold, outage, degrade, refuse, asleep, silent, slow, elsewhere. */
  async simulate(name: string, args: Record<string, unknown> = {}): Promise<void> {
    const answer = await fetch(`${this.url}/api/sim`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: this.url },
      body: JSON.stringify({ name, args }),
    });
    if (!answer.ok) throw new Error(`${name}: ${answer.status} ${await answer.text()}`);
  }

  log(): string {
    return readFileSync(this.#logFile, "utf8");
  }

  /** Made out of the samples. The files in `config/` itself belong to this computer, and a fresh clone has none. */
  #config(): string {
    const folder = join(this.#folder, "config");
    mkdirSync(folder, { recursive: true });
    for (const name of ["app.json", "paper.json", "real.json"]) {
      copyFileSync(join(ROOT, "config", `${name}.sample`), join(folder, name));
    }
    const { configure } = this.options;
    if (configure !== undefined) {
      const file = join(folder, "app.json");
      writeFileSync(file, JSON.stringify(configure(JSON.parse(readFileSync(file, "utf8")) as AppConfig)));
    }
    return folder;
  }

  get #logFile(): string {
    return join(this.#folder, "output.txt");
  }

  async #answers(): Promise<boolean> {
    if (this.#process?.exitCode !== null) throw new Error(`the simulator ended:\n${this.log()}`);
    return fetch(`${this.url}/health`).then((answer) => answer.ok, () => false);
  }
}

/** Every test gets a simulator of its own; `simulatorOptions` changes how it is started. */
export const test = base.extend<{ simulatorOptions: SimulatorOptions; simulator: Simulator }>({
  simulatorOptions: [{ startAt: QUIET }, { option: true }],
  simulator: async ({ simulatorOptions }, use) => {
    const simulator = await Simulator.start(simulatorOptions);
    await use(simulator);
    await simulator.end();
  },
});

export { expect } from "@playwright/test";

async function until(isDone: () => Promise<boolean>, ms: number, complaint: () => string): Promise<void> {
  const end = performance.now() + ms;
  while (!(await isDone())) {
    if (performance.now() > end) throw new Error(complaint());
    await new Promise((done) => setTimeout(done, 50));
  }
}

function freePort(): Promise<number> {
  return new Promise((done, fail) => {
    const probe = createServer();
    probe.once("error", fail);
    probe.listen(0, "127.0.0.1", () => {
      const address = probe.address();
      probe.close(() => (address !== null && typeof address === "object" ? done(address.port) : fail(new Error("no port"))));
    });
  });
}
