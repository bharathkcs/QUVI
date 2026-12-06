import type { Page } from "@playwright/test";
import { ADMIN_EMAIL, apiLogin, checkA11y, expect, newEmail, settle, test } from "./fixtures";

const token = (page: Page, name: string) => page.evaluate((n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim(), name);

test("settings: a personal colour theme recolours the whole app and survives a reload", async ({ page, baseURL }) => {
  const user = await apiLogin(String(baseURL), newEmail("theme"));
  await page.context().addCookies((await user.storageState()).cookies);
  await user.dispose();
  await page.goto("/settings/#appearance");
  await page.getByRole("button", { name: /Appearance/ }).click();
  const themes = page.getByRole("radiogroup", { name: "Colour theme" });
  await expect(themes.getByRole("radio", { name: /Site colours/ })).toHaveAttribute("aria-checked", "true");   // default

  await themes.getByRole("radio", { name: /Ocean/ }).click();
  await expect.poll(() => token(page, "--action")).toBe("#0369a1");
  await settle(page);
  await checkA11y(page, "settings: ocean theme");
  await page.reload();
  expect(await token(page, "--action"), "painted before any request, from the remembered palette").toBe("#0369a1");

  await page.getByRole("button", { name: /Appearance/ }).click();
  await themes.getByRole("radio", { name: /Custom/ }).click();
  await expect(page.getByLabel("Buttons")).toBeVisible();
  await page.getByLabel("Buttons").fill("#7c2d12");
  await expect.poll(() => token(page, "--action")).toBe("#7c2d12");
});

test("console: Colours changes the theme for every visitor, and can lock it", async ({ page, browser, baseURL }) => {
  test.setTimeout(120_000);
  const admin = await apiLogin(String(baseURL), ADMIN_EMAIL);
  await page.context().addCookies((await admin.storageState()).cookies);
  await admin.dispose();
  try {
    await page.goto("/console#colours");
    const name = page.getByLabel("Your name");
    if (await name.count()) { await name.fill("E2E Admin"); await page.getByRole("button", { name: "Continue" }).click(); }
    await expect(page.getByRole("heading", { name: "Colours", level: 1 })).toBeVisible();
    await page.getByRole("radiogroup", { name: "Colour theme for everyone" }).getByRole("radio", { name: /Sunset/ }).click();
    await page.getByLabel(/Everyone sees these colours/).check();
    await settle(page);
    await checkA11y(page, "console: colours");
    await page.getByRole("button", { name: "Save for everyone" }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Save for everyone" }).click();
    await expect(page.getByText("Everyone now sees the new colours.")).toBeVisible();

    const visitor = await browser.newPage();                          // a different person, signed out, fresh browser
    await visitor.goto("/");
    await expect.poll(() => token(visitor, "--action")).toBe("#c2410c");
    await visitor.close();

    const other = await browser.newContext();                         // a signed-in person cannot override a locked theme
    const u = await apiLogin(String(baseURL), newEmail("locked"));
    await other.addCookies((await u.storageState()).cookies);
    await u.dispose();
    const p2 = await other.newPage();
    await p2.goto("/settings/#appearance");
    await p2.getByRole("button", { name: /Appearance/ }).click();
    await expect(p2.getByText("Your admin has set the colours for everyone.")).toBeVisible();
    await expect(p2.getByRole("radio", { name: /Ocean/ })).toBeDisabled();
    await expect.poll(() => token(p2, "--action")).toBe("#c2410c");
    await other.close();
  } finally {                                                          // put the site back for the other tests
    for (const [key, value] of [["ui.palette", "quvi"], ["ui.lock_palette", false]] as const)
      await page.request.put(`/api/v1/admin/config/${key}`, { data: { value }, timeout: 10_000 }).catch(() => undefined);
  }
});
