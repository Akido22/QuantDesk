import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  timeout: 180_000,
  expect: { timeout: 20_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://127.0.0.1:5173",
    trace: "off",
    screenshot: "off",
    locale: "ru-RU",
    browserName: "firefox",
    headless: true,
    launchOptions: { args: ["--disable-gpu", "--disable-dev-shm-usage"] },
  },
});
