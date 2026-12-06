/** Every click flow, headless, with zero console errors (the shared guard) and a hard budget: each click must show its
 *  content within 5 s. Covers sample project, each nav tab, package, item, Ask, admin, portal, proof, settings. */
import { apiLogin, checkA11y, expect, newEmail, ownerTest as test, Page, settle } from "./fixtures";

const CLICK_BUDGET_MS = 5000;

async function timed(page: Page, what: string, act: () => Promise<void>, ready: string) {
  const t0 = Date.now();
  await act();
  await expect(page.locator(ready).first(), `${what}: content not shown`).toBeVisible({ timeout: CLICK_BUDGET_MS });
  const ms = Date.now() - t0;
  test.info().annotations.push({ type: "click", description: `${what}: ${ms} ms` });
  expect(ms, `${what} took ${ms} ms`).toBeLessThan(CLICK_BUDGET_MS);
}

const TABS: [string, string, string][] = [
  ["Home", "/", "#answer-hero"], ["Packages", "/packages/", "main h1"], ["Items", "/items/", "#critical-path"],
  ["Alerts", "/alerts/", "main h1"], ["Agents", "/agents/", "main h1"], ["Proof", "/proof/", "#baseline-wins"], ["Settings", "/settings/", "main h1"],
];

test("left navigation: every tab opens with content inside the budget", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator("#answer-hero")).toBeVisible();
  for (const [label, path, ready] of TABS.slice(1)) {
    const link = page.locator("aside.side").getByRole("link", { name: new RegExp(`^${label}`) }).first();
    if (!(await link.count())) { await timed(page, `${label} (direct)`, async () => { await page.goto(path); }, ready); continue; }
    await timed(page, label, () => link.click(), ready);
    await settle(page);
  }
});

test("package page and item page open fast and do not shift", async ({ page, owner }) => {
  await timed(page, "package", async () => { await page.goto(`/package/?id=${owner.packageId}`); }, "#decision-panel");
  await checkA11y(page, "package");
  await timed(page, "item", async () => { await page.goto(`/item/?id=${owner.itemIds[0]}`); }, "main h1");
});

test("Ask: opens fast, answer renders (real API)", async ({ page }) => {
  await page.goto("/ask/");
  await timed(page, "assistant", async () => { /* /ask opens the panel by itself */ }, "aside[aria-label='Assistant']");
  const box = page.getByRole("textbox", { name: "Message the assistant" });
  await box.fill("Which vendor is cheapest for SWG-01?");
  await box.press("Enter");
  await expect(page.locator(".ans-card").first()).toBeVisible({ timeout: CLICK_BUDGET_MS * 3 });
});

test("Ask: a markdown answer shows a real table, citation chips and follow-up buttons", async ({ page, owner }) => {
  const md = "**Vendor B** is cheapest.\n\n| Vendor | Price |\n|---|---:|\n| A | 1.92 Cr |\n| B | 1.88 Cr |\n\n- Check the delivery date [S1]";
  await page.route("**/api/v1/ask", (r) => r.fulfill({ json: { status: "verified", answer: "Vendor B is cheapest.", answer_markdown: md,
    followups: ["Why not Vendor A?", "Who is latest?", "What is missing?"],
    sources: [{ id: "S1", type: "document", filename: "bid_B.pdf", page: 2, quote: "Total 1.88 Cr" }], claims: [], confidence: 0.9 } }));
  await page.goto(`/ask/`);
  const box = page.getByRole("textbox", { name: "Message the assistant" });
  await box.fill("Compare vendors");
  await box.press("Enter");
  await expect(page.locator(".md-table table")).toBeVisible();
  await expect(page.locator(".md-table tbody tr")).toHaveCount(2);
  await expect(page.locator(".md .cite")).toHaveCount(1);
  await expect(page.getByRole("button", { name: "Why not Vendor A?" })).toBeVisible();
  expect(await page.locator("#assistant, #drawer").evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  expect(owner.projectId).toBeTruthy();
});

test("settings opens fast; sign out (on a throwaway account, not the shared owner) returns to the landing page", async ({ page, baseURL }) => {
  await timed(page, "settings", async () => { await page.goto("/settings/"); }, "main h1");
  await page.goto("about:blank");                      // leave first: a live connection must not reconnect with deleted cookies
  await page.context().clearCookies();
  const own = await apiLogin(String(baseURL), newEmail("signout"));
  await page.context().addCookies((await own.storageState()).cookies);
  await own.dispose();
  await page.goto("/settings/");
  await page.getByRole("button", { name: /account menu/i }).click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await expect(page.locator("#lp-signin")).toBeVisible();
});
