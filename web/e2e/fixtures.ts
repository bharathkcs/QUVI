/** Shared e2e fixtures: every test runs with a guard that fails it on any browser console error, uncaught page error or
 *  failed network request (HTTP status >= 400 or a network failure), unless the test declares that exact response as
 *  expected (for example the 401 of a wrong PIN). Requests the browser cancels itself (net::ERR_ABORTED: navigating away
 *  closes the live-update stream and prefetches) are not failures. `checkA11y` runs axe-core and fails on any serious or
 *  critical violation. Accounts are created through the real login API with synthetic emails. */
import AxeBuilder from "@axe-core/playwright";
import { APIRequestContext, expect, Page, request as pwRequest, test as base } from "@playwright/test";
import { readFileSync } from "node:fs";
import { join } from "node:path";

export const PIN = "1234";
export const ADMIN_EMAIL = "admin-e2e@example.com";
/** Loading the demo runs the whole agent pipeline (rules only); allow for a slow first run. */
export const DEMO_TIMEOUT = 180_000;
export const FIXTURES = join(__dirname, "fixtures");
let seq = 0;
export const newEmail = (tag: string) => `e2e-${tag}-${Date.now().toString(36)}-${(seq++).toString(36)}@example.com`;

export interface Expected { status: number; url: RegExp }
interface Guard { problems: string[]; expect: (e: Expected) => void }

export interface Owner { email: string; projectId: string; packageId: string; itemIds: string[]; state: Awaited<ReturnType<APIRequestContext["storageState"]>> }

function watch(page: Page, g: { problems: string[]; allowed: Expected[] }) {
  const ok = (status: number, url: string) => g.allowed.some((a) => a.status === status && a.url.test(url));
  page.on("console", (m) => {
    if (m.type() !== "error") return;
    const text = m.text();
    // Chrome logs every 4xx/5xx as "Failed to load resource"; those are judged by the response handler below.
    if (/^Failed to load resource: the server responded with a status of (\d+)/.test(text)) {
      const status = Number(RegExp.$1);
      if (ok(status, m.location().url || "")) return;
      if (g.allowed.some((a) => a.status === status)) return;
    }
    g.problems.push(`console error on ${page.url()}: ${text}`);
  });
  page.on("pageerror", (e) => g.problems.push(`page error on ${page.url()}: ${e.message}`));
  page.on("requestfailed", (r) => {
    const why = r.failure()?.errorText || "";
    if (why.includes("ERR_ABORTED")) return;
    g.problems.push(`request failed: ${r.method()} ${r.url()} ${why}`);
  });
  page.on("response", (r) => {
    if (r.status() < 400 || ok(r.status(), r.url())) return;
    g.problems.push(`HTTP ${r.status()}: ${r.request().method()} ${r.url()}`);
  });
}

/** Signs in (or registers) through the API and returns a request context holding the session cookie. */
export async function apiLogin(baseURL: string, email: string, password = PIN): Promise<APIRequestContext> {
  const ctx = await pwRequest.newContext({ baseURL });
  const r = await ctx.post("/api/v1/auth/login", { data: { email, password } });
  expect(r.status(), `login ${email}`).toBe(200);
  return ctx;
}

/** A demo project for the account behind `ctx` (each call creates a new one). */
export async function loadDemo(ctx: APIRequestContext, mode: "recorded" | "live" = "recorded") {
  const r = await ctx.post(`/api/v1/demo/load?mode=${mode}`, { timeout: DEMO_TIMEOUT });
  expect(r.status()).toBe(200);
  const { project_id: projectId } = await r.json();
  const pkgs = await (await ctx.get(`/api/v1/projects/${projectId}/packages`)).json();
  const items = await (await ctx.get(`/api/v1/projects/${projectId}/items`)).json();
  return { projectId: projectId as string, packageId: pkgs[0].id as string, itemIds: items.map((i: { id: string }) => i.id) as string[] };
}

export async function pendingAward(ctx: APIRequestContext, projectId: string) {
  const ds = await (await ctx.get(`/api/v1/decisions/pending?project_id=${projectId}`)).json();
  return ds.find((d: { type: string }) => d.type === "award") as { id: string; subject: { recommended: string } };
}

/** Makes the app open on `projectId` (the project picker keeps its choice in localStorage). */
export async function openProject(page: Page, projectId: string) {
  await page.addInitScript((id) => { try { localStorage.setItem("pd_project", id); } catch { /* storage off */ } }, projectId);
}

export async function checkA11y(page: Page, where: string) {
  const res = await new AxeBuilder({ page }).analyze();
  const bad = res.violations.filter((v) => v.impact === "serious" || v.impact === "critical")
    .map((v) => `${v.id} (${v.impact}) x${v.nodes.length}: ${v.nodes.slice(0, 3).map((n) => n.target.join(" ")).join(" | ")}`);
  expect(bad, `axe serious/critical violations on ${where}`).toEqual([]);
}

/** Waits until the page has stopped loading data (the live-update stream never ends, so networkidle is not used). */
export async function settle(page: Page) {
  await page.waitForLoadState("domcontentloaded");
  await expect(page.locator(".sk").first()).toHaveCount(0, { timeout: 30_000 });
}

/** Landing page -> account card, on the Sign in or Create account tab, then submits it. */
export async function uiAuth(page: Page, tab: "signin" | "signup", email: string, password = PIN, name = "") {
  await page.goto("/");
  await page.getByRole("button", { name: tab === "signin" ? "Sign in" : "Create account" }).first().click();
  await expect(page.getByRole("tab", { name: tab === "signin" ? "Sign in" : "Create account" })).toHaveAttribute("aria-selected", "true");
  if (name) await page.getByLabel("Your name (optional)").fill(name);
  await page.getByLabel("Your email").fill(email);
  await page.locator("#login-password").fill(password);
  await page.locator("#start .login-go").click();
}

export const fixturePdf = (name: string) => ({ name, mimeType: "application/pdf", buffer: readFileSync(join(FIXTURES, name)) });

type Fixtures = { guard: Guard };
type WorkerFixtures = { owner: Owner };

export const test = base.extend<Fixtures, WorkerFixtures>({
  owner: [async ({}, use, info) => {
    const baseURL = String(info.project.use.baseURL);
    const email = newEmail("owner");
    const ctx = await apiLogin(baseURL, email);
    const demo = await loadDemo(ctx, "recorded");
    const state = await ctx.storageState();
    await ctx.dispose();
    await use({ email, ...demo, state });
  }, { scope: "worker", timeout: DEMO_TIMEOUT + 30_000 }],

  guard: [async ({ page }, use) => {
    const g = { problems: [] as string[], allowed: [] as Expected[] };
    watch(page, g);
    await use({ problems: g.problems, expect: (e) => g.allowed.push(e) });
    expect(g.problems, "console errors / failed requests").toEqual([]);
  }, { auto: true }],
});

/** Tests that run signed in as the shared owner, on the owner's recorded demo project. */
export const ownerTest = test.extend({
  storageState: async ({ owner }, use) => { await use(owner.state); },
  page: async ({ page, owner }, use) => { await openProject(page, owner.projectId); await use(page); },
});

export { expect };
export type { Page };
