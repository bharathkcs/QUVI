import { checkA11y, DEMO_TIMEOUT, expect, newEmail, settle, test, uiAuth } from "./fixtures";
import type { Page } from "@playwright/test";

async function signUp(page: Page, tag: string) {
  await uiAuth(page, "signup", newEmail(tag));
  await expect(page.locator("#demo-recorded")).toBeVisible();
}

test.describe("demo", () => {
  test.setTimeout(DEMO_TIMEOUT + 60_000);

  test("recorded demo loads and the home page answers first", async ({ page }) => {
    await signUp(page, "recorded");
    await page.locator("#demo-recorded").click();
    const hero = page.locator("#answer-hero");
    await expect(hero).toBeVisible({ timeout: DEMO_TIMEOUT });
    await expect(hero).toContainText("Can SWG-01 be awarded today?");
    await expect(page.locator("#mode-badge")).toHaveCount(0);
    await expect(page.locator("body")).not.toContainText(/synthetic|Recorded run/i);
    await expect(page.locator("#w-needs-you")).toBeVisible();
    await settle(page);
    await checkA11y(page, "home (recorded demo)");

    await hero.getByRole("link", { name: /See proof|Send clarification/ }).first().click();
    await expect(page).toHaveURL(/\/package\/\?id=/);
    await expect(page.getByRole("heading", { name: /SWG-01/ })).toBeVisible();
  });

  test("live demo loads with rules only", async ({ page }) => {
    await signUp(page, "live");
    await page.locator("#demo").click();
    await expect(page.locator("#answer-hero")).toBeVisible({ timeout: DEMO_TIMEOUT });
    await expect(page.locator("#ai-fab")).toBeVisible();
    await settle(page);
    await checkA11y(page, "home (live demo)");
  });

  test("after the sample opens, the project menu leads back to starting your own project", async ({ page }) => {
    await signUp(page, "switch");
    await page.locator("#demo-recorded").click();
    await expect(page.locator("#answer-hero")).toBeVisible({ timeout: DEMO_TIMEOUT });
    await page.locator(".pswitch-btn").click();
    await expect(page.getByRole("menu", { name: "Projects" })).toBeVisible();
    await page.locator("#pm-new").click();
    await expect(page).toHaveURL(/\/new\/$/);
  });
});
