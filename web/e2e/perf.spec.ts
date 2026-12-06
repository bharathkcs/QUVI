/** Page-load vitals for home and proof, measured in Chromium with the browser's own PerformanceObserver (not Lighthouse:
 *  no CPU or network throttling, localhost). Records FCP, LCP, CLS, long-task blocking time and the JavaScript actually
 *  transferred, and holds them to the "good" thresholds of Core Web Vitals. Numbers are attached to the test result. */
import { writeFileSync } from "node:fs";
import { expect, newEmail, ownerTest as test, test as plainTest, uiAuth } from "./fixtures";

interface Vitals { fcp: number; lcp: number; cls: number; tbt: number; jsKB: number; jsCount: number }

const LCP_GOOD_MS = 2500;
const CLS_GOOD = 0.1;
const TBT_BUDGET_MS = 200;
const JS_BUDGET_KB = 200;          // first-load JS budget for the home route, as transferred (gzip/br)

for (const [name, route, ready] of [["home", "/", "#answer-hero"], ["proof", "/proof/", "#baseline-wins"], ["package", "/package/?id=", "#decision-panel"]] as const) {
  test(`vitals: ${name}`, async ({ page, owner }, info) => {
    const path = name === "package" ? route + owner.packageId : route;
    await page.addInitScript(() => {
      const w = window as unknown as { __v: { lcp: number; cls: number; tbt: number } };
      w.__v = { lcp: 0, cls: 0, tbt: 0 };
      new PerformanceObserver((l) => { for (const e of l.getEntries()) w.__v.lcp = e.startTime; }).observe({ type: "largest-contentful-paint", buffered: true });
      new PerformanceObserver((l) => { for (const e of l.getEntries() as (PerformanceEntry & { value: number; hadRecentInput: boolean })[]) if (!e.hadRecentInput) w.__v.cls += e.value; })
        .observe({ type: "layout-shift", buffered: true });
      new PerformanceObserver((l) => { for (const e of l.getEntries()) w.__v.tbt += Math.max(0, e.duration - 50); }).observe({ type: "longtask", buffered: true });
    });
    await page.goto(path);                         // warm the cache of the static files once, as a returning user
    await page.goto(path);
    await expect(page.locator(ready)).toBeVisible();
    await page.waitForTimeout(1500);
    const v: Vitals = await page.evaluate(() => {
      const w = window as unknown as { __v: { lcp: number; cls: number; tbt: number } };
      const fcp = performance.getEntriesByName("first-contentful-paint")[0]?.startTime ?? 0;
      // first-load JS: scripts requested before the load event (Next prefetches other routes' code afterwards, when idle)
      const loadEnd = (performance.getEntriesByType("navigation")[0] as PerformanceNavigationTiming).loadEventEnd;
      const js = (performance.getEntriesByType("resource") as PerformanceResourceTiming[]).filter((r) => r.name.endsWith(".js") && r.startTime <= loadEnd);
      return { fcp, lcp: w.__v.lcp, cls: w.__v.cls, tbt: w.__v.tbt, jsKB: js.reduce((a, r) => a + r.encodedBodySize, 0) / 1024, jsCount: js.length };
    });
    writeFileSync(info.outputPath(`vitals-${name}.json`), JSON.stringify(v, null, 2));
    test.info().annotations.push({ type: "vitals", description: `${name}: FCP ${v.fcp.toFixed(0)} ms, LCP ${v.lcp.toFixed(0)} ms, CLS ${v.cls.toFixed(3)}, TBT ${v.tbt.toFixed(0)} ms, JS ${v.jsKB.toFixed(1)} kB in ${v.jsCount} files` });
    expect(v.lcp).toBeLessThan(LCP_GOOD_MS);
    expect(v.cls).toBeLessThan(CLS_GOOD);
    expect(v.tbt).toBeLessThan(TBT_BUDGET_MS);
    if (name === "home") expect(v.jsKB).toBeLessThan(JS_BUDGET_KB);
  });
}

/** Click-to-answer: "Try the sample project" (recorded run: a copy of a prebuilt template) must show the answer within
 *  5 s of the click, and one further navigation must finish within 5 s as well. Measured from the click, in the browser. */
const CLICK_BUDGET_MS = 5000;

plainTest("click budget: sample project answers within 5 s", async ({ page }, info) => {
  await uiAuth(page, "signup", newEmail("perf"));
  await expect(page.locator("#demo-recorded")).toBeVisible();
  const t0 = Date.now();
  await page.locator("#demo-recorded").click();
  await expect(page.locator("#answer-hero")).toBeVisible({ timeout: 60_000 });
  const demoMs = Date.now() - t0;
  const t1 = Date.now();
  await page.locator("#answer-hero").getByRole("link", { name: /See proof|Send clarification/ }).first().click();
  await expect(page).toHaveURL(/\/package\/\?id=/);
  await expect(page.getByRole("heading", { name: /SWG-01/ })).toBeVisible();
  const navMs = Date.now() - t1;
  info.annotations.push({ type: "clicks", description: `sample project ${demoMs} ms, open package ${navMs} ms` });
  expect(demoMs).toBeLessThan(CLICK_BUDGET_MS);
  expect(navMs).toBeLessThan(CLICK_BUDGET_MS);
});
