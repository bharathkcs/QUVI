import { ADMIN_EMAIL, apiLogin, checkA11y, expect, newEmail, PIN, settle, test, openProject, loadDemo } from "./fixtures";

test("settings: change the PIN, sign in with the new one, invite a person", async ({ page, baseURL, guard }) => {
  test.setTimeout(240_000);
  guard.expect({ status: 401, url: /\/api\/v1\/auth\/login$/ });
  const email = newEmail("settings");
  const api = await apiLogin(String(baseURL), email);
  const demo = await loadDemo(api, "live");
  const colleague = newEmail("colleague");
  await (await apiLogin(String(baseURL), colleague)).dispose();      // invitees must have signed in once
  await page.context().addCookies((await api.storageState()).cookies);
  await api.dispose();
  await openProject(page, demo.projectId);

  await page.goto("/settings/");
  await page.getByRole("button", { name: /Sign-in and access/ }).click();
  await settle(page);
  await checkA11y(page, "settings: sign-in and access");
  const pw = page.locator("#pw-form");
  await pw.getByLabel("Current password or PIN").fill(PIN);
  await pw.getByLabel("New password or PIN").fill("4321");
  await pw.getByRole("button", { name: "Change" }).click();
  await expect(page.getByText("Password or PIN changed.")).toBeVisible();

  const inv = page.locator("#invite-form");
  await inv.getByLabel("Their email").fill(colleague);
  await inv.getByLabel("Role").selectOption("approver");
  await inv.getByRole("button", { name: "Invite" }).click();
  await expect(page.getByText("Invited.")).toBeVisible();
  await expect(page.locator(".member-list")).toContainText(colleague);

  const old = await page.request.post("/api/v1/auth/login", { data: { email, password: PIN } });
  expect(old.status(), "the old PIN no longer works").toBe(401);
  const fresh = await page.request.post("/api/v1/auth/login", { data: { email, password: "4321" } });
  expect(fresh.status()).toBe(200);
});

test("admin console: an admin sees the overview; a normal user gets the plain 404", async ({ page, baseURL, guard }) => {
  guard.expect({ status: 404, url: /\/console\/?$/ });
  const user = await apiLogin(String(baseURL), newEmail("notadmin"));
  await page.context().addCookies((await user.storageState()).cookies);
  await user.dispose();
  const r = await page.goto("/console");
  expect(r?.status()).toBe(404);

  await page.context().clearCookies();
  const admin = await apiLogin(String(baseURL), ADMIN_EMAIL);
  await page.context().addCookies((await admin.storageState()).cookies);
  await admin.dispose();
  await page.goto("/console");
  await expect(page.getByRole("navigation", { name: "Console sections" })).toBeVisible();
  const name = page.getByLabel("Your name");
  if (await name.count()) { await name.fill("E2E Admin"); await page.getByRole("button", { name: "Continue" }).click(); }
  await expect(page.locator("#main h1, #main h2").first()).toBeVisible();
  await expect(page.getByRole("heading", { name: "Agent runs per day" })).toBeVisible();
  await expect(page.getByRole("cell", { name: "Vendor trust" })).toBeVisible();
  await expect(page.getByText("Open alerts")).toBeVisible();
  await page.screenshot({ path: "D:/dev-cache/admin-overview.png", fullPage: true });
  await checkA11y(page, "admin console");
});
