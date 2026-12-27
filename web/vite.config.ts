import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { gzipSync } from "node:zlib";
import { defineConfig, type Plugin } from "vite";

/** Where `npm run dev` finds the server; `python -m pachart run --sim` listens there. */
const DEV_SERVER = process.env["PACHART_DEV_SERVER"] ?? "http://127.0.0.1:8778";

/** Tells the server which build it serves, so that a page of an older build can reload itself. */
function buildFile(id: string): Plugin {
  return {
    name: "pachart-build-file",
    apply: "build",
    writeBundle(options) {
      writeFileSync(`${options.dir}/build.json`, `${JSON.stringify({ id })}\n`);
    },
  };
}

/** Lays a compressed copy beside every script and style, which the server sends instead: a third of the bytes for a phone. */
function compressedCopies(): Plugin {
  return {
    name: "pachart-compressed-copies",
    apply: "build",
    writeBundle({ dir = "" }, bundle) {
      for (const name of Object.keys(bundle).filter((file) => file.startsWith("assets/"))) {
        const path = join(dir, name);
        writeFileSync(`${path}.gz`, gzipSync(readFileSync(path), { level: 9 }));
      }
    },
  };
}

export default defineConfig(({ command }) => {
  const id = command === "build" ? Date.now().toString(36) : "dev";
  return {
    define: { __BUILD_ID__: JSON.stringify(id) },
    plugins: [compressedCopies(), buildFile(id)],
    build: { target: "es2023", assetsInlineLimit: 0, chunkSizeWarningLimit: 700 },
    server: {
      host: "127.0.0.1",
      port: 5180,
      strictPort: true,
      // The proxy leaves `Host` and `Origin` alone: by these two the server knows a page of another web site.
      proxy: {
        "/ws": { target: DEV_SERVER, ws: true },
        "/api": { target: DEV_SERVER },
      },
    },
  };
});
