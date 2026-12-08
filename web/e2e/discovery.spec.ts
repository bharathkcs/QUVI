import { checkA11y, expect, ownerTest as test, settle } from "./fixtures";

/** TRACK03 Step 7: Find suppliers on the Invitations tab. Discovery is off by default (outbound calls need the owner's
 *  approval), so the page says why instead of showing an empty or invented list. */
test("Find suppliers explains that discovery is off and invents nothing", async ({ page, owner }) => {
  await page.goto(`/package/?id=${owner.packageId}`);
  await expect(page.getByRole("heading", { name: /SWG-01/ })).toBeVisible();
  await page.getByRole("tab", { name: /Invitations/ }).click();
  await page.getByRole("button", { name: "Find new suppliers" }).click();          // the search is folded away until needed
  await page.getByLabel("Region").fill("Tamil Nadu");
  await page.getByRole("button", { name: "Find suppliers" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Supplier search is not set up on this server yet"})).toBeVisible({ timeout: 30_000 });
  await expect(page.locator(".fs-list")).toHaveCount(0);
  await settle(page);
  await checkA11y(page, "find suppliers");
});
