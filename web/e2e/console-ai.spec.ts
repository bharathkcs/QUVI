import { Page } from "@playwright/test";
import { ADMIN_EMAIL, apiLogin, checkA11y, expect, loadDemo, openProject, settle, test } from "./fixtures";

/** Admin console: AI control, Gmail connect and Governance; a console switch reaches the user's Settings at once. */
async function openConsole(page: Page, hash: string) {
  await page.goto(`/console#${hash}`);
  const name = page.getByLabel("Your name");
  if (await name.count()) { await name.fill("E2E Admin"); await page.getByRole("button", { name: "Continue" }).click(); }
  await settle(page);
}

test("console: AI control, Gmail connect and Governance; Gmail switch shows the user card", async ({ page, baseURL, guard }) => {
  test.setTimeout(240_000);
  guard.expect({ status: 422, url: /\/api\/v1\/admin\/admins$/ });     // "sign up first" is the expected refusal
  const admin = await apiLogin(String(baseURL), ADMIN_EMAIL);
  const demo = await loadDemo(admin, "recorded");
  await page.context().addCookies((await admin.storageState()).cookies);
  await admin.dispose();
  await openProject(page, demo.projectId);
  await page.setViewportSize({ width: 1440, height: 1000 });

  await openConsole(page, "ai-control");
  await expect(page.getByRole("heading", { name: "AI control" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Where the AI is used" })).toBeVisible();
  await expect(page.getByText("Bid leveling: reading and comparing bids")).toBeVisible();
  await expect(page.getByRole("link", { name: "Exact balance at OpenAI" })).toHaveAttribute("href", /platform\.openai\.com/);
  await page.screenshot({ path: "D:/dev-cache/shots/console-ai.png", fullPage: true });
  await checkA11y(page, "console AI control");

  await openConsole(page, "gmail");
  await expect(page.getByRole("heading", { name: "Gmail connect" })).toBeVisible();
  await expect(page.locator(".gm-uri code")).toContainText("/api/v1/integrations/gmail/callback");
  await page.getByLabel("Connect your Gmail on for everyone").click({ force: true });
  await page.getByRole("button", { name: "Apply" }).click();
  await expect(page.locator(".aic-master .chip")).toContainText("On");
  await page.screenshot({ path: "D:/dev-cache/shots/console-gmail.png", fullPage: true });
  await checkA11y(page, "console Gmail connect");

  await openConsole(page, "admins");
  await expect(page.getByRole("heading", { name: "Admins", exact: true })).toBeVisible();
  await expect(page.getByRole("cell", { name: /admin-e2e@example\.com/ })).toBeVisible();
  await page.getByLabel("Their email").fill("nobody-signed-up@example.com");
  await page.getByRole("button", { name: "Give access" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Give access" }).click();
  await expect(page.getByText("sign up first")).toBeVisible();
  await page.screenshot({ path: "D:/dev-cache/shots/console-admins.png", fullPage: true });
  await checkA11y(page, "console Admins");

  await openConsole(page, "governance");
  await expect(page.getByRole("heading", { name: "Governance", exact: true })).toBeVisible();
  await expect(page.getByRole("tab", { name: /Controls/ })).toBeVisible();
  await page.screenshot({ path: "D:/dev-cache/shots/console-gov.png", fullPage: true });

  await page.goto("/settings/#connections");
  await settle(page);
  const card = page.locator("#gmail-connect");
  await expect(card).toBeVisible();
  await expect(card).toContainText("every 7 days");
  await expect(card.getByRole("button", { name: "Connect Gmail" })).toBeDisabled();
  await page.screenshot({ path: "D:/dev-cache/shots/settings-gmail.png", fullPage: true });
  await checkA11y(page, "settings Gmail card");
});
