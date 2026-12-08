import { Page } from "@playwright/test";
import { ADMIN_EMAIL, apiLogin, checkA11y, expect, settle, test } from "./fixtures";

/** Console redesign: top section tabs with sub-tabs; Visitors, AI interactions and the live System health board. */
async function openConsole(page: Page, hash: string) {
  await page.goto(`/console#${hash}`);
  const name = page.getByLabel("Your name");
  if (await name.count()) { await name.fill("E2E Admin"); await page.getByRole("button", { name: "Continue" }).click(); }
  await settle(page);
}

const SECTIONS = ["Dashboard", "AI", "Oversight", "Connections", "Product", "People", "System"];

test("console: section tabs, sub-tabs, Visitors, AI interactions and live System health", async ({ page, baseURL }) => {
  test.setTimeout(180_000);
  const admin = await apiLogin(String(baseURL), ADMIN_EMAIL);
  await page.context().addCookies((await admin.storageState()).cookies);
  await admin.dispose();
  await page.setViewportSize({ width: 1440, height: 1000 });

  await openConsole(page, "overview");
  const tabs = page.getByRole("navigation", { name: "Console sections" });
  for (const s of SECTIONS) await expect(tabs.getByRole("link", { name: s, exact: true })).toBeVisible();
  await page.screenshot({ path: "D:/dev-cache/shots/console-overview.png", fullPage: true });

  await tabs.getByRole("link", { name: "People", exact: true }).click();
  const people = page.getByRole("navigation", { name: "People pages" });
  await expect(people.getByRole("link", { name: "Accounts" })).toHaveAttribute("aria-current", "page");
  await people.getByRole("link", { name: "Visitors" }).click();
  await settle(page);
  await expect(page.getByRole("heading", { name: "Visitors", exact: true })).toBeVisible();
  for (const h of ["Conversion funnel", "Top cities", "Top states and regions", "Countries", "Devices"]) await expect(page.getByRole("heading", { name: h })).toBeVisible();
  await page.screenshot({ path: "D:/dev-cache/shots/console-visitors.png", fullPage: true });
  await checkA11y(page, "console visitors");

  await openConsole(page, "ai-questions");
  await expect(page.getByRole("heading", { name: "AI interactions" })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Console sections" }).getByRole("link", { name: "AI", exact: true })).toHaveAttribute("aria-current", "true");
  await page.screenshot({ path: "D:/dev-cache/shots/console-ai-questions.png", fullPage: true });
  await checkA11y(page, "console AI interactions");

  await openConsole(page, "health");
  await expect(page.getByRole("heading", { name: "APIs, checked live" })).toBeVisible();
  await expect(page.locator(".adm-probe").first()).toBeVisible();
  await expect(page.locator(".adm-banner")).toBeVisible();
  await page.screenshot({ path: "D:/dev-cache/shots/console-health.png", fullPage: true });
  await checkA11y(page, "console system health");
});

test("landing: light canvas, the story plays, dark text on light", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("which bid to award");
  // the canvas is a light pastel gradient over a light page colour, never plain white or dark
  const bgImage = await page.locator(".lp").evaluate((el) => getComputedStyle(el).backgroundImage);
  expect(bgImage).toContain("linear-gradient");
  const pageBg = await page.locator("body").evaluate((el) => getComputedStyle(el).backgroundColor);
  expect(pageBg).toBe("rgb(243, 248, 255)");   // landing.css --lp-bg #f3f8ff
  await page.locator("#story").scrollIntoViewIfNeeded();
  await expect(page.getByRole("heading", { name: "Forty documents, one deadline" })).toBeVisible();
  await page.getByRole("tab", { name: /The fix/ }).click();
  await expect(page.getByRole("heading", { name: /With QUVI/ })).toBeVisible();
  await page.screenshot({ path: "D:/dev-cache/shots/landing-light.png", fullPage: true });
  await checkA11y(page, "landing light");
});
