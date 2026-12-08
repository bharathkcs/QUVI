import { checkA11y, expect, ownerTest as test, settle } from "./fixtures";

/** TRACK03 Step 6: the pre-qualification scorecard opens inside the supplier row, with five areas, and mock data says so. */
test("supplier row shows the pre-qualification scorecard inline, labelled as mock data", async ({ page, owner }) => {
  await page.goto(`/package/?id=${owner.packageId}`);
  await expect(page.getByRole("heading", { name: /SWG-01/ })).toBeVisible();
  await page.getByRole("tab", { name: /Bids/ }).click();
  const row = page.locator("table.pk2-bidtab tbody tr.pk2-click").first();
  await expect(row).toBeVisible({ timeout: 30_000 });
  await row.locator("button[aria-expanded]").click();
  const card = page.locator(".scorecard").first();
  await expect(card).toBeVisible({ timeout: 30_000 });
  await expect(card).toContainText("Pre-qualification");
  await expect(card).toContainText("mock mode");
  await expect(card.locator(".scl > li")).toHaveCount(5);
  await expect(page.locator("#drawer")).toHaveCount(0);            // inline, never a drawer
  await settle(page);
  await checkA11y(page, "scorecard");
});
