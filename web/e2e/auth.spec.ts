import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { checkA11y, expect, newEmail, PIN, test, uiAuth } from "./fixtures";

const ACCOUNT_MENU = /account menu/i;

test("landing: promise, nine agents, FAQ and the sign-in buttons are there", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("which bid to award");
  for (const name of ["Intake", "Vendor trust", "Bid leveling", "Submittal check", "Lead time", "Global watch", "Delivery risk", "Alternatives", "Ask"]) {
    await expect(page.locator("#agents").getByRole("heading", { name, exact: true })).toBeVisible();
  }
  await expect(page.locator("#faq details").first()).toBeVisible();
  await expect(page.getByRole("link", { name: "Privacy notice" })).toBeVisible();
  await checkA11y(page, "landing");
});

test("create account with a name, sign out, sign in with a wrong then the right PIN", async ({ page, guard }) => {
  guard.expect({ status: 401, url: /\/api\/v1\/auth\/login$/ });        // the wrong PIN below, on purpose
  const email = newEmail("login");
  await uiAuth(page, "signup", email, PIN, "Asha Rao");
  await expect(page.locator("#demo-recorded")).toBeVisible();
  await checkA11y(page, "first run (no project)");

  await page.getByRole("button", { name: ACCOUNT_MENU }).click();
  await expect(page.getByRole("menu")).toContainText("Asha Rao");
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText("which bid to award");

  await uiAuth(page, "signin", email, "9999");
  await expect(page.locator("#start-err")).toContainText(/password|PIN/i);
  await page.locator("#login-password").fill(PIN);
  await page.locator("#start .login-go").click();
  await expect(page.locator("#demo-recorded")).toBeVisible();
});

test("login: show/hide password and a too-short PIN is caught before the request", async ({ page }) => {
  await uiAuth(page, "signup", newEmail("short"), "12");
  await expect(page.locator("#start-err")).toHaveText("Use at least 4 characters.");
  await page.getByRole("button", { name: "Show password" }).click();
  await expect(page.locator("#login-password")).toHaveAttribute("type", "text");
  await checkA11y(page, "sign-in card");
});

test("Try the demo: create an account and land on the sample project", async ({ page }) => {
  test.setTimeout(120_000);
  await page.goto("/");
  await page.locator("#lp-demo").click();
  await page.getByLabel("Your email").fill(newEmail("trydemo"));
  await page.locator("#login-password").fill(PIN);
  await page.locator("#start .login-go").click();
  await expect(page.locator("#answer-hero")).toBeVisible({ timeout: 30_000 });
});

/** The newest reset code emailed to `email` (the test server writes emails to the outbox folder). */
function emailedCode(email: string): string {
  const box = join(String(process.env.PDESK_E2E_DIR), "outbox");
  const mails = readdirSync(box).map((f) => readFileSync(join(box, f), "utf8")).filter((x) => x.includes(email));
  return mails.map((x) => /Your code is (\d{6})/.exec(x)?.[1] ?? "").filter(Boolean).pop() ?? "";
}

test("forgot password: the emailed 6-digit code resets the password and signs in", async ({ page }) => {
  const email = newEmail("forgot");
  await uiAuth(page, "signup", email, PIN);
  await expect(page.locator("aside.side")).toBeVisible({ timeout: 30_000 });
  await page.context().clearCookies();
  await page.goto("/");
  await page.getByRole("button", { name: "Sign in" }).first().click();
  await page.locator("#forgot-link").click();
  await page.getByLabel("Your email").fill(email);
  await page.getByRole("button", { name: "Send code" }).click();
  await expect.poll(() => emailedCode(email), { timeout: 10_000 }).toMatch(/^\d{6}$/);
  await page.getByLabel("6-digit code").fill(emailedCode(email));
  await page.locator("#reset-password").fill("5678");
  await page.getByRole("button", { name: "Set new password and sign in" }).click();
  await expect(page.locator("aside.side")).toBeVisible({ timeout: 30_000 });
  await checkA11y(page, "signed in after reset");
});
