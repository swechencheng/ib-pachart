import { defineConfig } from "vitest/config";

export default defineConfig({
  define: { __BUILD_ID__: JSON.stringify("test") },
  test: {
    include: ["tests/**/*.test.{ts,tsx}"],
    environment: "node",
    coverage: { provider: "v8", include: ["src/**"], exclude: ["src/main.tsx", "src/**/*.d.ts"], reporter: ["text-summary"] },
  },
});
