/** Key pages at 375 / 768 / 1280 px in light and dark: no horizontal page scroll, axe clean, and screenshots into
 *  docs/screenshots/ (desktop + mobile, light + dark) for the README and the landing page. */
import { join } from "node:path";
import { checkA11y, expect, ownerTest as test, settle } from "./fixtures";
import type { Page } from "@playwright/test";

const SHOTS = join(__dirname, "..", "..", "docs", "screenshots");
const WIDTHS = [375, 768, 1280] as const;
const SCHEMES = ["light", "dark"] as const;

async function noSideScroll(page: Page, where: string) {
  const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(over, `${where}: page scrolls sideways by ${over}px`).toBeLessThanOrEqual(1);
}

async function shoot(page: Page, name: string, width: number, scheme: string) {
  if (width === 768) return;                                   // screenshots: desktop + mobile only
  await page.screenshot({ path: join(SHOTS, `${name}-${width === 375 ? "mobile" : "desktop"}-${scheme}.png`), fullPage: width !== 375 });
  // small JPEGs of two screens for the public landing page (web/public/shots)
  if (width === 1280 && (name === "home" || name === "package")) {
    await page.screenshot({ path: join(__dirname, "..", "public", "shots", `${name}-desktop-${scheme}.jpg`), type: "jpeg", quality: 72 });
  }
}

for (const scheme of SCHEMES) {
  for (const width of WIDTHS) {
    test(`key pages at ${width}px (${scheme})`, async ({ page, owner }) => {
      test.setTimeout(180_000);
      await page.setViewportSize({ width, height: width === 375 ? 812 : 900 });
      await page.emulateMedia({ colorScheme: scheme, reducedMotion: "reduce" });
      // Light is the default whatever the computer prefers; dark is the person's own choice, saved on their profile.
      const me = await page.request.patch("/api/v1/me", { data: { theme: scheme } });
      expect(me.status()).toBe(200);
      const pages: [string, string, string][] = [
        ["home", "/", "#answer-hero"], ["package", `/package/?id=${owner.packageId}`, "#decision-panel"],
        ["item", `/item/?id=${owner.itemIds[0]}`, "main h1"], ["proof", "/proof/", "#baseline-wins"], ["items", "/items/", "#critical-path"],
      ];
      for (const [name, path, sel] of pages) {
        await page.goto(path);
        await expect(page.locator(sel).first()).toBeVisible();
        await settle(page);
        await expect(page.locator("html")).toHaveAttribute("data-theme", scheme);
        await noSideScroll(page, `${name} @${width}`);
        await checkA11y(page, `${name} @${width} ${scheme}`);
        if (name !== "items") await shoot(page, name, width, scheme);
      }
    });
  }
}

test.describe("signed out", () => {
  test.use({ storageState: { cookies: [], origins: [] } });
  for (const scheme of SCHEMES) {
    for (const width of WIDTHS) {
      test(`login at ${width}px (${scheme})`, async ({ page }) => {
        await page.setViewportSize({ width, height: width === 375 ? 812 : 900 });
        await page.emulateMedia({ colorScheme: scheme, reducedMotion: "reduce" });
        await page.goto("/");
        await expect(page.getByRole("heading", { level: 1 })).toContainText("which bid to award");
        await noSideScroll(page, `landing @${width}`);
        await checkA11y(page, `landing @${width} ${scheme}`);
        await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
        await page.waitForTimeout(300);
        await page.evaluate(() => window.scrollTo(0, 0));
        await shoot(page, "landing", width, scheme);
        await page.getByRole("button", { name: "Sign in" }).first().click();
        await expect(page.getByRole("heading", { name: "Welcome back" })).toBeVisible();
        await noSideScroll(page, `login @${width}`);
        await checkA11y(page, `login @${width} ${scheme}`);
        await shoot(page, "login", width, scheme);
      });
    }
  }
});
