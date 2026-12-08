import { apiLogin, expect, fixturePdf, newEmail, openProject, test } from "./fixtures";

/** TRACK03 Step 1: adding bids and opening them run as background jobs; the page shows the step, never a frozen request. */
test("add two bids by hand, then open and compare them as a background job", async ({ page, baseURL }) => {
  test.setTimeout(240_000);
  const email = newEmail("jobs");
  const api = await apiLogin(String(baseURL), email);
  const proj = await (await api.post("/api/v1/projects", { data: { name: "Jobs e2e", site_city: "Austin", currency: "USD" } })).json();
  const pkg = await (await api.post(`/api/v1/projects/${proj.id}/packages`, { data: { code: "TRF-E2E", title: "Pad-mount transformer" } })).json();
  const state = await api.storageState();
  await api.dispose();
  await page.context().addCookies(state.cookies);
  await openProject(page, proj.id);

  const jobPolls: string[] = [];
  page.on("request", (r) => { if (/\/api\/v1\/jobs\//.test(r.url())) jobPolls.push(r.url()); });
  await page.goto(`/package/?id=${pkg.id}`);
  await page.getByRole("tab", { name: /Bids/ }).click();

  for (const [vendor, file] of [["Vendor X Transformers (synthetic)", "own_bid_SYNTHETIC.pdf"], ["Vendor Y Power (synthetic)", "corrected_bid_SYNTHETIC.pdf"]]) {
    const form = page.locator("form.addbid");
    await form.getByLabel("Supplier name").fill(vendor);
    await form.locator("input[type=file]").setInputFiles(fixturePdf(file));
    await form.getByRole("button", { name: "Add bid" }).click();
    await expect(page.getByText("Bid added and sealed.").first()).toBeVisible({ timeout: 60_000 });
  }
  await page.locator("#early").click();
  await page.getByLabel("Reason").fill("Both quotes are in");
  await page.getByRole("button", { name: "Open early" }).click();
  await expect(page.getByText("Bids opened and compared.").first()).toBeVisible({ timeout: 180_000 });
  expect(jobPolls.length, "the page polled the job instead of waiting on one long request").toBeGreaterThan(0);
});
