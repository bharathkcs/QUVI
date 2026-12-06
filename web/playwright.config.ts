import { defineConfig, devices } from "@playwright/test";
import { randomBytes } from "node:crypto";
import { mkdirSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

/** E2E against the real backend: FastAPI serves the static export (web/out) and the API on one origin, exactly as in
 *  production. Every run gets a fresh temporary SQLite database, storage and outbox, a random session secret, LLM off,
 *  password login required and the in-process scheduler off. Build first: `npm run build`. */
const PORT = Number(process.env.E2E_PORT || 8765);
const BASE_URL = `http://127.0.0.1:${PORT}`;
const BACKEND_DIR = resolve(__dirname, "..", "backend");
/** E2E_PYTHON overrides the interpreter (CI installs the backend into the runner's own Python, not backend/.venv). */
const PYTHON = process.env.E2E_PYTHON || (process.platform === "win32" ? ".venv\\Scripts\\python.exe" : ".venv/bin/python");
export const ADMIN_EMAIL = "admin-e2e@example.com";

/** One temp folder per run; workers re-read this config, so the folder is passed on through the environment. */
function runDir(): string {
  if (!process.env.PDESK_E2E_DIR) process.env.PDESK_E2E_DIR = mkdtempSync(join(tmpdir(), "pdesk-e2e-"));
  return process.env.PDESK_E2E_DIR;
}
const dir = runDir();
for (const sub of ["storage", "outbox"]) mkdirSync(join(dir, sub), { recursive: true });
mkdirSync(resolve(__dirname, "..", "docs", "screenshots"), { recursive: true });

export default defineConfig({
  testDir: "./e2e",
  outputDir: "./test-results",
  timeout: 90_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: [["list"], ["html", { open: "never", outputFolder: "playwright-report" }]],
  use: {
    baseURL: BASE_URL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    colorScheme: "light",
    locale: "en-IN",
    timezoneId: "Asia/Kolkata",
  },
  projects: [
    // reducedMotion: below-the-fold landing blocks otherwise sit at opacity 0 until scrolled to, which axe reports as
    // low contrast; the reveal animation already switches off for reduced motion (landing.tsx Reveal)
    { name: "chromium", testIgnore: /walkthrough\.spec\.ts/,
      use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 900 }, reducedMotion: "reduce" } },
    { name: "walkthrough", testMatch: /walkthrough\.spec\.ts/,
      use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 800 }, video: { mode: "on", size: { width: 1280, height: 800 } } } },
  ],
  webServer: {
    command: `${PYTHON} -m uvicorn app.main:app --host 127.0.0.1 --port ${PORT}`,
    cwd: BACKEND_DIR,
    url: `${BASE_URL}/health`,
    timeout: 180_000,
    reuseExistingServer: false,
    stdout: "ignore",
    stderr: "pipe",
    env: {
      PDESK_ENV_FILE: "none",
      APP_ENV: "test",
      DATABASE_URL: `sqlite:///${join(dir, "e2e.db").replace(/\\/g, "/")}`,
      STORAGE_DIR: join(dir, "storage"),
      OUTBOX_DIR: join(dir, "outbox"),
      SESSION_SECRET: randomBytes(48).toString("hex"),
      LLM_MODE: "off",
      AUTH_REQUIRED: "true",
      SCHEDULER: "off",
      ADMIN_EMAILS: ADMIN_EMAIL,
      APP_BASE_URL: BASE_URL,
      API_BASE_URL: BASE_URL,
      CORS_ORIGINS: BASE_URL,
      LOG_FORMAT: "text",
      PYTHONIOENCODING: "utf-8",
    },
  },
});
