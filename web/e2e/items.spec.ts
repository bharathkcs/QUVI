import { checkA11y, expect, ownerTest as test, settle } from "./fixtures";

test("equipment tracker: the critical path explains the finish date in plain words", async ({ page }) => {
  await page.goto("/items/");
  const cp = page.locator("#critical-path");
  await expect(cp).toBeVisible();
  await expect(cp.locator(".cp-verdict")).toContainText("If everything arrives as planned");
  await expect(cp.locator("table.cp-table tbody tr").first()).toBeVisible();
  await settle(page);
  await checkA11y(page, "items");
});

test("every item page opens; the clause matrix shows coverage", async ({ page, owner }) => {
  let withClauses = 0;
  for (const id of owner.itemIds) {
    await page.goto(`/item/?id=${id}`);
    await expect(page.locator("main h1").first()).toBeVisible();
    await settle(page);
    await checkA11y(page, `item ${id}`);
    for (const tab of ["Journey", "Schedule & risk", "Alternatives", "History"]) {
      await page.getByRole("tab", { name: new RegExp(tab) }).click();
      await expect(page.getByRole("tabpanel")).toBeVisible();
    }
    await page.getByRole("tab", { name: /Supplier documents/ }).click();
    const more = page.locator("#evidence-matrix > summary");
    if (await more.count()) await more.click();
    const clauses = page.locator("#clauses");
    if (await clauses.count()) {
      withClauses += 1;
      await expect(clauses.locator(".cov-text")).toContainText(/clauses checked/);
      await expect(clauses.locator("table.clause-matrix tbody tr").first()).toBeVisible();
    }
  }
  expect(withClauses, "at least one item has a supplier document checked clause by clause").toBeGreaterThan(0);
});
