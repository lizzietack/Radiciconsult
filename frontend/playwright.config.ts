import { defineConfig } from "@playwright/test";

// Runs against an already-running stack (docker compose up). Override with E2E_BASE_URL.
export default defineConfig({
  testDir: "./e2e",
  timeout: 30_000,
  use: { baseURL: process.env.E2E_BASE_URL ?? "http://localhost:3000", trace: "off" },
  reporter: [["list"]],
});
