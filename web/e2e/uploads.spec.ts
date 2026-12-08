import { readFileSync } from "node:fs";
import { join } from "node:path";
import { apiLogin, checkA11y, expect, FIXTURES, newEmail, settle, test } from "./fixtures";

const TEMPLATES = join(__dirname, "..", "public", "templates");

/** TRACK03 Step 3: a new analyst sets up a real project with no sample data and no API calls after sign-in. */
test("own project: USD from the country, spec in Documents, bulk bids, tracker CSV, checklist", async ({ page, baseURL }) => {
  test.setTimeout(240_000);
  const api = await apiLogin(String(baseURL), newEmail("uploads"));
  const state = await api.storageState();
  await api.dispose();
  await page.context().addCookies(state.cookies);

  await page.goto("/new/");
  await page.getByLabel("Project name").fill("Substation USA");
  await page.getByLabel("Site country").selectOption("United States");
  await expect(page.getByLabel("Currency")).toHaveValue("USD");
  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page.getByRole("heading", { name: "Upload project files" })).toBeVisible();
  // files picked one at a time add up (no range selection); each can be removed on its own
  const pick = page.getByLabel("Project files", { exact: true });
  await pick.setInputFiles({ name: "spec-1.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4 synthetic") });
  await pick.setInputFiles({ name: "spec-10.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4 synthetic ten") });
  const picked = page.getByRole("list", { name: "Files to upload" }).getByRole("listitem");
  await expect(picked).toHaveCount(2);
  await page.getByRole("button", { name: "Remove spec-1.pdf" }).click();
  await expect(picked).toHaveCount(1);
  await expect(picked.first()).toContainText("spec-10.pdf");

  await page.goto("/");
  await expect(page.getByRole("region", { name: "Get started" })).toContainText("Create a package");

  await page.goto("/packages/");
  await page.getByRole("button", { name: /New package/ }).first().click();
  await page.getByLabel("Code").fill("TRF-01");
  await page.getByLabel("What are you buying?").fill("Pad-mount transformer");
  await page.getByLabel("Category").fill("transformer");
  await page.getByRole("button", { name: "Create package" }).click();
  await expect(page.getByRole("heading", { name: /TRF-01/ })).toBeVisible({ timeout: 30_000 });

  await page.getByRole("tab", { name: /Documents/ }).click();
  await page.locator("#doc-kind").selectOption("spec");
  await page.locator("#doc-file").setInputFiles(join(FIXTURES, "own_bid_SYNTHETIC.pdf"));
  await page.getByRole("button", { name: "Add file" }).click();
  await expect(page.getByText("File added.").first()).toBeVisible({ timeout: 60_000 });

  await page.getByRole("tab", { name: /Bids/ }).click();
  await page.getByLabel("Bid files").setInputFiles([join(FIXTURES, "own_bid_SYNTHETIC.pdf"), join(FIXTURES, "corrected_bid_SYNTHETIC.pdf")]);
  const names = page.locator("table.bulk-bids input");
  await expect(names).toHaveCount(2, { timeout: 60_000 });
  for (const [i, fallback] of ["Supplier One (synthetic)", "Supplier Two (synthetic)"].entries()) {
    if (!(await names.nth(i).inputValue())) await names.nth(i).fill(fallback);
  }
  await page.getByRole("button", { name: "Add 2 bids" }).click();
  await expect(page.getByText("Bids added and sealed.").first()).toBeVisible({ timeout: 120_000 });
  await expect(page.locator("table.pk2-bidtab tbody tr")).toHaveCount(2);
  await settle(page);
  await checkA11y(page, "bids with bulk add");

  await page.goto("/items/");
  const csv = readFileSync(join(TEMPLATES, "schedule.csv"), "utf-8") + "A-1,Energise transformer,TRF-01,2027-05-01,10\n";
  await page.locator(".tracker-up input[type=file]").setInputFiles({ name: "schedule.csv", mimeType: "text/csv", buffer: Buffer.from(csv) });
  await expect(page.getByText("items added or updated.").first()).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole("row", { name: /TRF-01/ }).first()).toBeVisible();
});
