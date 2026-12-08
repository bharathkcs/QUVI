/** A short recorded walkthrough (project "walkthrough", video on): sign-in, the recorded demo, the answer, the proof
 *  behind the price, and the proof page. The video is copied to docs/demo/walkthrough.webm. */
import { copyFileSync, mkdirSync } from "node:fs";
import { join } from "node:path";
import { DEMO_TIMEOUT, expect, newEmail, PIN, test } from "./fixtures";

const OUT = join(__dirname, "..", "..", "docs", "demo");

test("walkthrough video", async ({ page }) => {
  test.setTimeout(DEMO_TIMEOUT + 120_000);
  const pause = (ms = 1200) => page.waitForTimeout(ms);
  await page.goto("/");
  await pause(1500);
  // a fresh email has no account yet: "Sign in" answers 404 by design, so the walkthrough creates one
  await page.getByRole("button", { name: "Create account" }).first().click();
  await page.getByLabel("Your email").pressSequentially(newEmail("walk"), { delay: 25 });
  await page.locator("#login-password").pressSequentially(PIN, { delay: 120 });
  await pause(500);
  await page.locator("#start .login-go").click();
  await expect(page.locator("#demo-recorded")).toBeVisible();
  await pause();
  await page.locator("#demo-recorded").click();
  await expect(page.locator("#answer-hero")).toBeVisible({ timeout: DEMO_TIMEOUT });
  await pause(2500);
  // an answer's own link (the header's "All packages ready to award" link comes first and opens the list)
  await page.locator("#answer-hero .ah-list").getByRole("link").first().click();
  // the answer's link can open the package on another tab (e.g. Questions); the decision panel lives on Overview
  await page.getByRole("tab", { name: "Overview" }).click();
  await expect(page.locator("#recommendation")).toBeVisible();
  await page.getByRole("tab", { name: "Compare & award" }).click();
  await pause(2000);
  await page.locator("#waterfall").scrollIntoViewIfNeeded();
  await pause(1500);
  await page.locator("#waterfall button.wf-btn[title='See the line in the document']").first().click();
  await page.locator("#drawer").getByText("Show the page").click();
  await expect(page.locator("#drawer .pdfpage .hl").first()).toBeVisible();
  await pause(3000);
  await page.keyboard.press("Escape");
  await page.goto("/items/");
  await expect(page.locator("#critical-path")).toBeVisible();
  await pause(2500);
  await page.goto("/proof/");
  await expect(page.locator("#baseline-wins")).toBeVisible();
  await pause(3000);
  const video = page.video();
  await page.close();
  if (video) { mkdirSync(OUT, { recursive: true }); copyFileSync(await video.path(), join(OUT, "walkthrough.webm")); }
});
