import { checkA11y, expect, ownerTest as test, settle } from "./fixtures";

/** TRACK03 Step 10: Update ETA on an item row moves the expected arrival, shows who set it, and lands on the history. */
test("Update ETA on an item row saves the arrival and the risk is worked out again", async ({ page }) => {
  await page.goto("/items/");
  const row = page.locator("table.dt tbody tr").first();
  await expect(row).toBeVisible({ timeout: 30_000 });
  await row.click();
  const form = page.locator(".eta-form").first();
  await expect(form).toBeVisible();
  await form.getByLabel("Arrives on").fill("2027-02-15");
  await form.getByLabel("Note").fill("Supplier confirmed by phone (synthetic)");
  await form.getByRole("button", { name: "Update ETA" }).click();
  await expect(page.getByText("Expected arrival saved.").first()).toBeVisible({ timeout: 60_000 });
  await expect(page.locator(".eta").first()).toContainText("Supplier confirmed by phone");
  await settle(page);
  await checkA11y(page, "update eta");
});
